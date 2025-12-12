# mcd_mas/agent_optimizer.py

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Dict, List, Tuple, Optional

from .data_structures import (
    MINUTES_PER_DAY,
    ContractType,
    ContractLimits,
    DEFAULT_LIMITS,
    Employee,
    StoreConfig,
    ShiftAssignment,
    Roster,
)


@dataclass
class OptimiserAgent:
    """
    Two-step optimiser:

      1) **Daily repair** (min shift length):
         For every employee/day, look at *continuous work blocks* (across all stations).
         If a block is shorter than contract.min_shift_hours, we try to EXTEND it
         (forward/backward in slot steps) without breaking:
            - store opening/closing
            - availability
            - rest vs previous/next day
            - weekly max hours

      2) **Weekly top-up (FULL_TIME / PART_TIME only)**:
         After daily repair, if a week is still below min_week_hours, we try to
         add hours ONLY by EXTENDING existing shifts on days where the employee
         already works:

            - no new isolated 2h blocks
            - extensions must stay inside store opening/closing
            - extensions must be inside availability
            - must respect rest vs previous/next day
            - must not exceed weekly max hours

      Any remaining MIN_WEEK violations after this means the pattern is
      genuinely impossible to fix with given availability + contract limits.
    """

    min_rest_hours: float = 10.0
    contract_limits: Dict[ContractType, ContractLimits] = field(
        default_factory=lambda: DEFAULT_LIMITS
    )

    # -------------------------------------------------------------
    # Grouping helpers
    # -------------------------------------------------------------
    def _group_by_employee_day(
        self, assignments: List[ShiftAssignment]
    ) -> Dict[str, Dict[int, List[ShiftAssignment]]]:
        by_emp_day: Dict[str, Dict[int, List[ShiftAssignment]]] = {}
        for a in assignments:
            emp_map = by_emp_day.setdefault(a.employee_id, {})
            emp_map.setdefault(a.day_index, []).append(a)

        # sort each day list by start time
        for emp_id in by_emp_day:
            for day in by_emp_day[emp_id]:
                by_emp_day[emp_id][day].sort(key=lambda x: x.start_minute)
        return by_emp_day

    def _week_hours_all(
        self, assignments: List[ShiftAssignment]
    ) -> Dict[str, Dict[int, float]]:
        week_hours: Dict[str, Dict[int, float]] = {}
        for a in assignments:
            w = a.day_index // 7
            emp_map = week_hours.setdefault(a.employee_id, {})
            emp_map[w] = emp_map.get(w, 0.0) + (a.end_minute - a.start_minute) / 60.0
        return week_hours

    # -------------------------------------------------------------
    # Availability & rest helpers
    # -------------------------------------------------------------
    def _is_available_for_window(
        self,
        emp: Employee,
        day: int,
        start_min: int,
        end_min: int,
    ) -> bool:
        """
        True if there exists an AvailabilityWindow on this day that fully covers [start_min, end_min].
        """
        for aw in emp.availability:
            if aw.day_index != day:
                continue
            if start_min >= aw.start_minute and end_min <= aw.end_minute:
                return True
        return False

    def _rest_ok_after_extension(
        self,
        emp_id: str,
        day: int,
        new_end_minute: int,
        by_emp_day: Dict[str, Dict[int, List[ShiftAssignment]]],
    ) -> bool:
        """
        Check rest from this extended (or new) shift to the NEXT day's earliest shift.
        If there is no next-day shift, rest is effectively infinite.
        """
        next_day = day + 1
        emp_days = by_emp_day.get(emp_id, {})
        if next_day not in emp_days:
            return True

        next_shifts = emp_days[next_day]
        first_next = min(next_shifts, key=lambda x: x.start_minute)

        prev_end_global = day * MINUTES_PER_DAY + new_end_minute
        next_start_global = next_day * MINUTES_PER_DAY + first_next.start_minute
        rest_hours = (next_start_global - prev_end_global) / 60.0

        return rest_hours >= self.min_rest_hours - 1e-6

    def _rest_ok_before_extension(
        self,
        emp_id: str,
        day: int,
        new_start_minute: int,
        by_emp_day: Dict[str, Dict[int, List[ShiftAssignment]]],
    ) -> bool:
        """
        Check rest from PREVIOUS day's last shift to this extended (or new) shift.
        If there is no previous-day shift, rest is effectively infinite.
        """
        if day <= 0:
            return True

        emp_days = by_emp_day.get(emp_id, {})
        prev_day = day - 1
        if prev_day not in emp_days:
            return True

        prev_shifts = emp_days[prev_day]
        last_prev = max(prev_shifts, key=lambda x: x.end_minute)

        prev_end_global = prev_day * MINUTES_PER_DAY + last_prev.end_minute
        curr_start_global = day * MINUTES_PER_DAY + new_start_minute
        rest_hours = (curr_start_global - prev_end_global) / 60.0

        return rest_hours >= self.min_rest_hours - 1e-6

    # -------------------------------------------------------------
    # Daily blocks helper
    # -------------------------------------------------------------
    def _daily_blocks(
        self,
        day_shifts: List[ShiftAssignment],
    ) -> List[Tuple[int, int, ShiftAssignment, ShiftAssignment]]:
        """
        Build continuous work blocks for a single day, across ALL stations.

        Returns list of tuples:
          (block_start, block_end, first_shift_obj, last_shift_obj)
        where first/last are references into day_shifts (mutating them mutates roster).
        """
        if not day_shifts:
            return []

        # day_shifts expected sorted by start_minute
        blocks: List[Tuple[int, int, ShiftAssignment, ShiftAssignment]] = []

        cur_start = day_shifts[0].start_minute
        cur_end = day_shifts[0].end_minute
        first_shift = day_shifts[0]
        last_shift = day_shifts[0]

        for s in day_shifts[1:]:
            if s.start_minute <= cur_end:  # overlaps/touches → same block
                if s.end_minute > cur_end:
                    cur_end = s.end_minute
                    last_shift = s
            else:
                # close current block
                blocks.append((cur_start, cur_end, first_shift, last_shift))
                # start new block
                cur_start = s.start_minute
                cur_end = s.end_minute
                first_shift = s
                last_shift = s

        # final block
        blocks.append((cur_start, cur_end, first_shift, last_shift))
        return blocks

    # -------------------------------------------------------------
    # STEP 1 – Repair short daily blocks
    # -------------------------------------------------------------
    def _repair_min_shifts(
        self,
        new_assignments: List[ShiftAssignment],
        employees: Dict[str, Employee],
        store: StoreConfig,
    ) -> Tuple[List[ShiftAssignment], Dict[str, Dict[int, float]]]:
        """
        Mutates new_assignments in-place to try to fix any daily continuous blocks
        shorter than min_shift_hours for each employee/day.

        Returns:
          (new_assignments, updated_week_hours)
        """
        slot = store.slot_minutes
        slot_hours = slot / 60.0

        by_emp_day = self._group_by_employee_day(new_assignments)
        week_hours_all = self._week_hours_all(new_assignments)

        for emp_id, emp in employees.items():
            limits = self.contract_limits[emp.contract_type]
            min_shift_hours = limits.min_shift_hours

            if min_shift_hours <= 0:
                continue

            emp_days = by_emp_day.get(emp_id, {})
            for day in sorted(emp_days.keys()):
                day_shifts = emp_days[day]
                if not day_shifts:
                    continue

                blocks = self._daily_blocks(day_shifts)
                if not blocks:
                    continue

                week_idx = day // 7
                # ensure key exists
                week_hours_all.setdefault(emp_id, {})
                curr_week_hours = week_hours_all[emp_id].get(week_idx, 0.0)

                for block_start, block_end, first_s, last_s in blocks:
                    duration_hours = (block_end - block_start) / 60.0
                    if duration_hours + 1e-6 >= min_shift_hours:
                        continue  # already OK

                    needed = min_shift_hours - duration_hours
                    if needed <= 1e-6:
                        continue

                    # cannot exceed weekly max
                    remaining_week = max(0.0, limits.max_week_hours - curr_week_hours)
                    if remaining_week <= 1e-6:
                        continue

                    extra_possible = min(needed, remaining_week)

                    block_s = block_start
                    block_e = block_end

                    # Try to extend in slot steps, forward first, then backward
                    while extra_possible > 1e-6:
                        extended = False

                        # --- try forward (extend last_s) ---
                        cand_end = last_s.end_minute + slot
                        if cand_end <= store.closing_time + 1e-6:
                            if (
                                self._is_available_for_window(
                                    emp, day, block_s, cand_end
                                )
                                and self._rest_ok_after_extension(
                                    emp_id, day, cand_end, by_emp_day
                                )
                                and curr_week_hours + slot_hours
                                <= limits.max_week_hours + 1e-6
                            ):
                                # apply extension
                                last_s.end_minute = cand_end
                                block_e = cand_end
                                curr_week_hours += slot_hours
                                extra_possible -= slot_hours
                                extended = True

                        # --- try backward (extend first_s) ---
                        if extra_possible > 1e-6 and not extended:
                            cand_start = first_s.start_minute - slot
                            if cand_start >= store.opening_time - 1e-6:
                                if (
                                    self._is_available_for_window(
                                        emp, day, cand_start, block_e
                                    )
                                    and self._rest_ok_before_extension(
                                        emp_id, day, cand_start, by_emp_day
                                    )
                                    and curr_week_hours + slot_hours
                                    <= limits.max_week_hours + 1e-6
                                ):
                                    first_s.start_minute = cand_start
                                    block_s = cand_start
                                    curr_week_hours += slot_hours
                                    extra_possible -= slot_hours
                                    extended = True

                        if not extended:
                            # no way to extend this block further
                            break

                    # update stored week hours
                    week_hours_all[emp_id][week_idx] = curr_week_hours

        # Rebuild by_emp_day: shift times have changed
        by_emp_day = self._group_by_employee_day(new_assignments)
        # Recompute week hours based on final shift times
        week_hours_all = self._week_hours_all(new_assignments)
        return new_assignments, week_hours_all

    # -------------------------------------------------------------
    # STEP 2 – Weekly top-up for FT/PT via EXTENSIONS ONLY
    # -------------------------------------------------------------
    def _topup_weekly_hours(
        self,
        new_assignments: List[ShiftAssignment],
        employees: Dict[str, Employee],
        store: StoreConfig,
        week_hours_all: Dict[str, Dict[int, float]],
        num_days: int = 14,
    ) -> List[ShiftAssignment]:
        """
        Top up weekly hours ONLY by extending existing shifts on days
        where the employee already works (Option A).

        No new isolated shifts are created.
        """

        slot = store.slot_minutes
        slot_hours = slot / 60.0

        by_emp_day = self._group_by_employee_day(new_assignments)

        for emp_id, emp in employees.items():
            if emp.contract_type not in (ContractType.FULL_TIME, ContractType.PART_TIME):
                continue  # only top-up FT/PT

            limits = self.contract_limits[emp.contract_type]

            for week in (0, 1):
                start_day = week * 7
                end_day = min((week + 1) * 7, num_days)
                if start_day >= end_day:
                    continue

                worked = week_hours_all.get(emp_id, {}).get(week, 0.0)
                min_required = limits.min_week_hours
                max_allowed = limits.max_week_hours

                if worked + 1e-6 >= min_required:
                    continue

                # how many hours we can still add this week
                remaining_capacity = max(0.0, max_allowed - worked)
                if remaining_capacity <= 1e-6:
                    continue

                needed = max(0.0, min_required - worked)
                needed = min(needed, remaining_capacity)

                if needed <= 1e-6:
                    continue

                emp_days = by_emp_day.get(emp_id, {})

                # Only touch days where the employee ALREADY has at least one shift
                for day in range(start_day, end_day):
                    if needed <= 1e-6:
                        break

                    if day not in emp_days:
                        continue

                    day_shifts = emp_days[day]
                    if not day_shifts:
                        continue

                    # Build continuous blocks for this day
                    blocks = self._daily_blocks(day_shifts)
                    if not blocks:
                        continue

                    # Try to extend blocks, starting from the LAST block of the day
                    # so we bias towards pushing later in the day.
                    for block_start, block_end, first_s, last_s in reversed(blocks):
                        if needed <= 1e-6:
                            break

                        # ------------------------------------
                        # Extend FORWARD (end later in the day)
                        # ------------------------------------
                        while needed > 1e-6:
                            cand_end = last_s.end_minute + slot

                            # respect store closing time
                            if cand_end > store.closing_time + 1e-6:
                                break

                            # respect availability (whole block)
                            if not self._is_available_for_window(
                                emp, day, block_start, cand_end
                            ):
                                break

                            # respect rest to next day
                            if not self._rest_ok_after_extension(
                                emp_id, day, cand_end, by_emp_day
                            ):
                                break

                            # respect weekly max hours
                            if worked + slot_hours > max_allowed + 1e-6:
                                break

                            # apply extension
                            last_s.end_minute = cand_end
                            block_end = cand_end
                            worked += slot_hours
                            needed -= slot_hours
                            week_hours_all.setdefault(emp_id, {})
                            week_hours_all[emp_id][week] = worked

                            if needed <= 1e-6:
                                break

                        # ------------------------------------
                        # Extend BACKWARD (start earlier)
                        # ------------------------------------
                        # Only try if still below min weekly hours
                        while needed > 1e-6:
                            cand_start = first_s.start_minute - slot

                            # respect store opening time
                            if cand_start < store.opening_time - 1e-6:
                                break

                            # respect availability (whole block)
                            if not self._is_available_for_window(
                                emp, day, cand_start, block_end
                            ):
                                break

                            # respect rest from previous day
                            if not self._rest_ok_before_extension(
                                emp_id, day, cand_start, by_emp_day
                            ):
                                break

                            # respect weekly max hours
                            if worked + slot_hours > max_allowed + 1e-6:
                                break

                            # apply extension
                            first_s.start_minute = cand_start
                            block_start = cand_start
                            worked += slot_hours
                            needed -= slot_hours
                            week_hours_all.setdefault(emp_id, {})
                            week_hours_all[emp_id][week] = worked

                            if needed <= 1e-6:
                                break

                # update summary map
                week_hours_all.setdefault(emp_id, {})
                week_hours_all[emp_id][week] = worked

        return new_assignments

    # -------------------------------------------------------------
    # PUBLIC ENTRY
    # -------------------------------------------------------------
    def add_topup_hours(
        self,
        roster: Roster,
        employees: Dict[str, Employee],
        store: StoreConfig,
        num_days: int = 14,
    ) -> Roster:
        """
        1) Repair daily min-shift blocks (all contract types).
        2) Top up weekly hours for FULL_TIME / PART_TIME with valid extensions
           of existing shifts (no new isolated short shifts).

        Returns a new Roster.
        """
        # Work on a mutable copy
        new_assignments: List[ShiftAssignment] = list(roster.assignments)

        # STEP 1: daily repair (min shift per block)
        new_assignments, week_hours_all = self._repair_min_shifts(
            new_assignments, employees, store
        )

        # STEP 2: weekly top-up via extension-only
        new_assignments = self._topup_weekly_hours(
            new_assignments, employees, store, week_hours_all, num_days=num_days
        )

        return Roster(assignments=new_assignments)
