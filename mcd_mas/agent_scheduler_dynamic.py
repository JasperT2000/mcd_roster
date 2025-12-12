# mcd_mas/agent_scheduler_dynamic.py

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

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
class DynamicSchedulerAgent:
    """
    Demand-first scheduler using SEGMENTS (Morning/Lunch/Afternoon/Dinner),
    not individual 30-minute slots.

    For each day, for each segment, for each station:
      - We know the required staff count from StoreDemandAgent.
      - We assign entire segment blocks [seg_start, seg_end] to employees.

    This guarantees:
      - No tiny fragments (< min_shift_hours).
      - Demand is met per segment/station where possible.
      - Availability, skills, weekly max hours, and rest constraints are enforced.
    """

    min_rest_hours: float = 10.0
    contract_limits: Dict[ContractType, ContractLimits] = field(
        default_factory=lambda: DEFAULT_LIMITS
    )

    # --------------------------------------------------------
    # Helper: availability for full segment
    # --------------------------------------------------------
    def _available_for_segment(
        self,
        emp: Employee,
        day: int,
        seg_start: int,
        seg_end: int,
    ) -> bool:
        """
        True if there exists an AvailabilityWindow on this day that fully
        covers [seg_start, seg_end].
        """
        for aw in emp.availability:
            if aw.day_index != day:
                continue
            if aw.start_minute <= seg_start and aw.end_minute >= seg_end:
                return True
        return False

    # --------------------------------------------------------
    # Helper: overlap check within same day
    # --------------------------------------------------------
    def _overlaps_same_day(
        self,
        assignments: List[ShiftAssignment],
        emp_id: str,
        day: int,
        seg_start: int,
        seg_end: int,
    ) -> bool:
        """
        Returns True if [seg_start, seg_end] overlaps any existing shift
        for this employee on this day.
        """
        for a in assignments:
            if a.employee_id != emp_id or a.day_index != day:
                continue
            # strict overlap check
            if not (seg_end <= a.start_minute or seg_start >= a.end_minute):
                return True
        return False

    # --------------------------------------------------------
    # Helper: rest check vs previous day
    # --------------------------------------------------------
    def _rest_ok_previous_day(
        self,
        assignments: List[ShiftAssignment],
        emp_id: str,
        day: int,
        new_start: int,
    ) -> bool:
        """
        Check 10h rest from previous day's last shift to this new shift.
        """
        if day <= 0:
            return True

        prev_day = day - 1
        last_prev: ShiftAssignment | None = None
        for a in assignments:
            if a.employee_id == emp_id and a.day_index == prev_day:
                if (last_prev is None) or (a.end_minute > last_prev.end_minute):
                    last_prev = a

        if last_prev is None:
            return True

        prev_end_global = prev_day * MINUTES_PER_DAY + last_prev.end_minute
        curr_start_global = day * MINUTES_PER_DAY + new_start
        rest_hours = (curr_start_global - prev_end_global) / 60.0

        return rest_hours >= self.min_rest_hours - 1e-6

    # --------------------------------------------------------
    # Helper: contract priority (lower is better)
    # --------------------------------------------------------
    def _contract_priority(self, ct: ContractType) -> int:
        if ct == ContractType.FULL_TIME:
            return 0
        if ct == ContractType.PART_TIME:
            return 1
        return 2  # CASUAL last

    # --------------------------------------------------------
    # MAIN: build_dynamic_roster
    # --------------------------------------------------------
    def build_dynamic_roster(
        self,
        store: StoreConfig,
        employees: Dict[str, Employee],
        demand_agent,
        num_days: int = 14,
    ) -> Roster:
        """
        Build an initial roster that:
          - Meets demand per segment/station (where possible).
          - Uses full segments as shifts.
          - Respects availability, skills, weekly max hours and rest.

        Min weekly hours are NOT enforced here; they are handled later
        (soft) by OptimiserAgent.
        """

        assignments: List[ShiftAssignment] = []

        # Track hours: per employee, per week (0 / 1)
        week_hours: Dict[str, Dict[int, float]] = {
            emp_id: {0: 0.0, 1: 0.0} for emp_id in employees.keys()
        }
        total_hours: Dict[str, float] = {emp_id: 0.0 for emp_id in employees.keys()}

        for day in range(num_days):
            week_idx = day // 7

            # Day demand: seg_name -> {start, end, demand{station:count}, period}
            day_demand = demand_agent.get_day_demands(day)

            # Sort segments by start time for stability
            seg_items: List[Tuple[str, Dict]] = sorted(
                day_demand.items(), key=lambda kv: kv[1]["start"]
            )

            for seg_name, seg_info in seg_items:
                seg_start = seg_info["start"]
                seg_end = seg_info["end"]
                seg_hours = (seg_end - seg_start) / 60.0

                # For each station, assign required staff for this segment
                for station_name, station_obj in store.stations.items():
                    required_count = seg_info["demand"].get(station_name, 0)
                    if required_count <= 0:
                        continue

                    for _ in range(required_count):
                        # Build candidate list
                        candidates: List[str] = []

                        for emp_id, emp in employees.items():
                            # Skill gate
                            if station_obj.required_skill and (
                                station_obj.required_skill not in emp.skills
                            ):
                                continue

                            # Availability: must cover full segment
                            if not self._available_for_segment(
                                emp, day, seg_start, seg_end
                            ):
                                continue

                            # Overlap with same-day shifts
                            if self._overlaps_same_day(
                                assignments, emp_id, day, seg_start, seg_end
                            ):
                                continue

                            # Weekly max hours
                            limits = self.contract_limits[emp.contract_type]
                            if (
                                week_hours[emp_id][week_idx] + seg_hours
                                > limits.max_week_hours + 1e-6
                            ):
                                continue

                            # Rest against previous day
                            if not self._rest_ok_previous_day(
                                assignments, emp_id, day, seg_start
                            ):
                                continue

                            candidates.append(emp_id)

                        if not candidates:
                            # Not enough staff / availability to fully meet demand
                            # for this station/segment; move on.
                            continue

                        # Choose "best" candidate:
                        #   1) FULL_TIME → PART_TIME → CASUAL
                        #   2) lower current week hours
                        #   3) lower total hours
                        def _cand_key(eid: str):
                            emp = employees[eid]
                            return (
                                self._contract_priority(emp.contract_type),
                                week_hours[eid][week_idx],
                                total_hours[eid],
                            )

                        chosen_emp_id = min(candidates, key=_cand_key)
                        chosen_emp = employees[chosen_emp_id]

                        # Assign full segment
                        new_shift = ShiftAssignment(
                            employee_id=chosen_emp_id,
                            day_index=day,
                            start_minute=seg_start,
                            end_minute=seg_end,
                            station=station_name,
                        )
                        assignments.append(new_shift)

                        # Update hours
                        week_hours[chosen_emp_id][week_idx] += seg_hours
                        total_hours[chosen_emp_id] += seg_hours

        return Roster(assignments=assignments)
