# mcd_mas/agent_constraints.py

from __future__ import annotations
from dataclasses import dataclass
from typing import List, Dict

from .data_structures import (
    Employee,
    StoreConfig,
    Roster,
    ShiftAssignment,
    ContractType,
    ContractLimits,
    DEFAULT_LIMITS,
    MINUTES_PER_DAY,
)


# -----------------------------------------------------------
# Violation Types
# -----------------------------------------------------------

@dataclass
class ConstraintViolation:
    code: str          # e.g., "REST", "MIN_WEEK", "MIN_SHIFT"
    severity: str      # "HARD" or "SOFT"
    message: str       # human-readable
    employee_id: str
    day: int | None = None


# -----------------------------------------------------------
# ConstraintAgent
# -----------------------------------------------------------

@dataclass
class ConstraintAgent:
    """
    Validates a roster against:

      HARD:
        - Min weekly hours for FULL_TIME / PART_TIME
        - Max weekly hours (all types)
        - 10h rest between days (if an employee works both days)
        - Minimum shift length (per continuous work block per day)

      SOFT:
        - (currently none; you can add employee preferences later)

    IMPORTANT:
      - Min-shift is checked on the *continuous work block per day*,
        regardless of how many stations they switch between.

        Example:
          06:30–14:00 KITCHEN + 14:00–15:30 COUNTER
          → treated as one 06:30–15:30 block (9.0h) → OK if ≥ min_shift_hours.
    """

    contract_limits: Dict[ContractType, ContractLimits] = None
    min_rest_hours: float = 10.0

    def __post_init__(self):
        if self.contract_limits is None:
            self.contract_limits = DEFAULT_LIMITS

    # -------------------------------------------------------
    def validate(
        self,
        roster: Roster,
        employees: Dict[str, Employee],
        store: StoreConfig,
    ) -> List[ConstraintViolation]:

        violations: List[ConstraintViolation] = []

        # Group assignments by employee
        by_emp: Dict[str, List[ShiftAssignment]] = {
            emp_id: [] for emp_id in employees.keys()
        }
        for a in roster.assignments:
            if a.employee_id in by_emp:
                by_emp[a.employee_id].append(a)

        # Compute weekly hours
        week_hours: Dict[str, Dict[int, float]] = {
            emp_id: {0: 0.0, 1: 0.0} for emp_id in employees.keys()
        }

        for emp_id, shifts in by_emp.items():
            for a in shifts:
                week_idx = a.day_index // 7
                hours = (a.end_minute - a.start_minute) / 60.0
                week_hours[emp_id][week_idx] += hours

        # ---------------------------------------------------
        # Check weekly min/max hours
        # ---------------------------------------------------
        for emp_id, emp in employees.items():
            limits = self.contract_limits[emp.contract_type]

            for w in (0, 1):
                worked = week_hours[emp_id][w]

                # ===== MIN HOURS =====
                # FULL_TIME and PART_TIME → HARD constraint
                if emp.contract_type in (ContractType.FULL_TIME, ContractType.PART_TIME):
                    if worked + 1e-6 < limits.min_week_hours:
                        violations.append(
                            ConstraintViolation(
                                code="MIN_WEEK",
                                severity="HARD",
                                employee_id=emp_id,
                                day=None,
                                message=(
                                    f"{emp.name} works {worked:.1f}h but min is "
                                    f"{limits.min_week_hours}h"
                                ),
                            )
                        )
                # CASUALs have min_week_hours=0 in DEFAULT_LIMITS, so no check needed.

                # ===== MAX HOURS ===== (all contract types) – HARD
                if worked > limits.max_week_hours + 1e-6:
                    violations.append(
                        ConstraintViolation(
                            code="MAX_WEEK",
                            severity="HARD",
                            employee_id=emp_id,
                            day=None,
                            message=(
                                f"{emp.name} works {worked:.1f}h but max is "
                                f"{limits.max_week_hours}h"
                            ),
                        )
                    )

        # ---------------------------------------------------
        # Check REST between consecutive days
        # ---------------------------------------------------
        for emp_id, shifts in by_emp.items():
            # Group by day → list of shifts
            shifts_by_day: Dict[int, List[ShiftAssignment]] = {}
            for a in shifts:
                shifts_by_day.setdefault(a.day_index, []).append(a)

            for day in range(1, 14):
                prev_day = day - 1
                if prev_day not in shifts_by_day or day not in shifts_by_day:
                    continue

                # last shift on previous day
                last_prev = max(shifts_by_day[prev_day], key=lambda x: x.end_minute)
                # first shift on current day
                first_curr = min(shifts_by_day[day], key=lambda x: x.start_minute)

                prev_end_global = prev_day * MINUTES_PER_DAY + last_prev.end_minute
                curr_start_global = day * MINUTES_PER_DAY + first_curr.start_minute
                rest_hours = (curr_start_global - prev_end_global) / 60.0

                if rest_hours < self.min_rest_hours:
                    violations.append(
                        ConstraintViolation(
                            code="REST",
                            severity="HARD",
                            employee_id=emp_id,
                            day=day,
                            message=(
                                f"{employees[emp_id].name} has only {rest_hours:.1f}h "
                                f"rest before day {day}"
                            ),
                        )
                    )

        # ---------------------------------------------------
        # Check MIN SHIFT per continuous work block per day
        # ---------------------------------------------------
        for emp_id, emp in employees.items():
            limits = self.contract_limits[emp.contract_type]
            min_shift_hours = limits.min_shift_hours

            # No min shift requirement if min_shift_hours <= 0
            if min_shift_hours <= 0:
                continue

            day_map: Dict[int, List[ShiftAssignment]] = {}
            for a in by_emp.get(emp_id, []):
                day_map.setdefault(a.day_index, []).append(a)

            for day, shifts in day_map.items():
                if not shifts:
                    continue

                # Sort by start time
                shifts_sorted = sorted(shifts, key=lambda x: x.start_minute)

                # Build continuous work blocks (across *all* stations)
                # Any gap > 0 min breaks a block.
                blocks: List[tuple[int, int]] = []
                curr_start = shifts_sorted[0].start_minute
                curr_end = shifts_sorted[0].end_minute

                for s in shifts_sorted[1:]:
                    if s.start_minute <= curr_end:  # overlapping or touching
                        # Extend the current block
                        if s.end_minute > curr_end:
                            curr_end = s.end_minute
                    else:
                        # Gap → close previous block, start a new one
                        blocks.append((curr_start, curr_end))
                        curr_start = s.start_minute
                        curr_end = s.end_minute

                # Add the final block
                blocks.append((curr_start, curr_end))

                # Now enforce min-shift on each continuous block
                for b_start, b_end in blocks:
                    duration_hours = (b_end - b_start) / 60.0
                    if duration_hours + 1e-6 < min_shift_hours:
                        violations.append(
                            ConstraintViolation(
                                code="MIN_SHIFT",
                                severity="HARD",
                                employee_id=emp_id,
                                day=day,
                                message=(
                                    f"{emp.name} has only {duration_hours:.1f}h "
                                    f"of continuous work on day {day}, "
                                    f"but min shift is {min_shift_hours:.1f}h"
                                ),
                            )
                        )

        return violations
