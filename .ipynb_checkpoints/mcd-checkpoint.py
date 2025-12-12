from __future__ import annotations
from dataclasses import dataclass, field
from typing import List, Dict, Tuple, Optional
from enum import Enum

MINUTES_PER_DAY = 24 * 60


def hm_to_minutes(hm: str) -> int:
    """Convert 'HH:MM' to minutes since midnight."""
    h, m = map(int, hm.split(":"))
    return h * 60 + m


def minutes_to_hm(m: int) -> str:
    """Convert minutes since midnight back to 'HH:MM'."""
    m = m % MINUTES_PER_DAY
    h = m // 60
    mm = m % 60
    return f"{h:02d}:{mm:02d}"


class ContractType(str, Enum):
    FULL_TIME = "FULL_TIME"
    PART_TIME = "PART_TIME"
    CASUAL = "CASUAL"


@dataclass
class ContractLimits:
    min_week_hours: float
    max_week_hours: float
    min_shift_hours: float = 0.0


# Default contract limits – adjust later if brief/parameters differ
DEFAULT_LIMITS: Dict[ContractType, ContractLimits] = {
    ContractType.FULL_TIME: ContractLimits(35, 38, 3),
    ContractType.PART_TIME: ContractLimits(20, 32, 3),
    ContractType.CASUAL: ContractLimits(8, 24, 3),
}


@dataclass
class AvailabilityWindow:
    day_index: int  # 0–13 for 2 weeks
    start_minute: int
    end_minute: int


@dataclass
class Employee:
    id: str
    name: str
    contract_type: ContractType
    skills: List[str]
    availability: List[AvailabilityWindow] = field(default_factory=list)
    preferences: Dict[str, float] = field(default_factory=dict)  # optional, for later


@dataclass
class Station:
    name: str
    required_skill: Optional[str] = None  # e.g. "KITCHEN_SKILL", "MCCAFE_BARISTA"


@dataclass
class StoreConfig:
    name: str
    opening_time: int  # minutes since midnight
    closing_time: int  # minutes since midnight
    slot_minutes: int = 30
    stations: Dict[str, Station] = field(default_factory=dict)


@dataclass
class ShiftAssignment:
    employee_id: str
    day_index: int  # 0–13
    start_minute: int
    end_minute: int
    station: str

    @property
    def duration_minutes(self) -> int:
        return self.end_minute - self.start_minute


@dataclass
class Violation:
    code: str           # e.g. "MAX_WEEK_HOURS"
    severity: str       # "HARD" or "SOFT"
    message: str
    context: Dict[str, object] = field(default_factory=dict)


@dataclass
class Roster:
    assignments: List[ShiftAssignment] = field(default_factory=list)

    def assignments_by_employee(self) -> Dict[str, List[ShiftAssignment]]:
        """Group and sort assignments per employee by (day, start)."""
        result: Dict[str, List[ShiftAssignment]] = {}
        for a in self.assignments:
            result.setdefault(a.employee_id, []).append(a)
        for v in result.values():
            v.sort(key=lambda x: (x.day_index, x.start_minute))
        return result


def generate_time_slots(store: StoreConfig, num_days: int) -> List[Tuple[int, int, int]]:
    """
    Generate time slots across num_days.

    Returns list of tuples: (day_index, start_minute, end_minute)
    times are minutes since midnight (not global minutes).
    """
    slots: List[Tuple[int, int, int]] = []
    span = store.closing_time - store.opening_time
    n = span // store.slot_minutes

    for d in range(num_days):
        for i in range(n):
            start = store.opening_time + i * store.slot_minutes
            end = start + store.slot_minutes
            slots.append((d, start, end))
    return slots


def _weekly_hours_for_employee(
    assignments: List[ShiftAssignment],
) -> Dict[int, float]:
    """Return mapping week_index -> hours for this employee."""
    week_hours: Dict[int, float] = {}
    for a in assignments:
        week_index = a.day_index // 7
        week_hours.setdefault(week_index, 0.0)
        week_hours[week_index] += a.duration_minutes / 60.0
    return week_hours


def _is_within_availability(emp: Employee, a: ShiftAssignment) -> bool:
    """Return True if assignment lies wholly within at least one availability window."""
    for win in emp.availability:
        if win.day_index != a.day_index:
            continue
        if a.start_minute >= win.start_minute and a.end_minute <= win.end_minute:
            return True
    return False


def check_constraints(
    roster: Roster,
    employees: Dict[str, Employee],
    store: StoreConfig,
    contract_limits: Dict[ContractType, ContractLimits] = DEFAULT_LIMITS,
    min_rest_hours: float = 10.0,
) -> List[Violation]:
    """
    Core hard-constraint checker for a roster.

    Currently checks:
      - unknown employees
      - weekly hours min/max per contract type
      - minimum shift length
      - availability windows
      - skill vs station
      - overlapping shifts
      - 10-hour rest between consecutive shifts
    """
    violations: List[Violation] = []
    assignments_by_emp = roster.assignments_by_employee()

    for emp_id, emp_assignments in assignments_by_emp.items():
        emp = employees.get(emp_id)
        if not emp:
            violations.append(
                Violation(
                    code="UNKNOWN_EMPLOYEE",
                    severity="HARD",
                    message=f"Assignment references unknown employee '{emp_id}'",
                    context={"employee_id": emp_id},
                )
            )
            continue

        limits = contract_limits[emp.contract_type]

        # 1) Weekly hours min/max
        week_hours = _weekly_hours_for_employee(emp_assignments)
        for week_index, hours in week_hours.items():
            if hours < limits.min_week_hours - 1e-6:
                violations.append(
                    Violation(
                        code="MIN_WEEK_HOURS",
                        severity="HARD",
                        message=(
                            f"{emp.name} works {hours:.1f}h in week {week_index}, "
                            f"below minimum {limits.min_week_hours}h"
                        ),
                        context={
                            "employee_id": emp_id,
                            "week": week_index,
                            "hours": hours,
                        },
                    )
                )
            if hours > limits.max_week_hours + 1e-6:
                violations.append(
                    Violation(
                        code="MAX_WEEK_HOURS",
                        severity="HARD",
                        message=(
                            f"{emp.name} works {hours:.1f}h in week {week_index}, "
                            f"above maximum {limits.max_week_hours}h"
                        ),
                        context={
                            "employee_id": emp_id,
                            "week": week_index,
                            "hours": hours,
                        },
                    )
                )

        # 2) Per-shift checks: min length, availability, skills, overlap, rest
        prev_end_global: Optional[int] = None
        prev_day: Optional[int] = None

        for a in emp_assignments:
            # min shift length
            if a.duration_minutes < limits.min_shift_hours * 60:
                violations.append(
                    Violation(
                        code="MIN_SHIFT_LENGTH",
                        severity="HARD",
                        message=(
                            f"{emp.name} has shift shorter than "
                            f"{limits.min_shift_hours}h on day {a.day_index}"
                        ),
                        context={"employee_id": emp_id, "day": a.day_index},
                    )
                )

            # availability
            if not _is_within_availability(emp, a):
                violations.append(
                    Violation(
                        code="AVAILABILITY",
                        severity="HARD",
                        message=(
                            f"{emp.name} assigned outside availability "
                            f"on day {a.day_index}"
                        ),
                        context={"employee_id": emp_id, "day": a.day_index},
                    )
                )

            # skills vs station
            station_obj = store.stations.get(a.station)
            if station_obj and station_obj.required_skill:
                if station_obj.required_skill not in emp.skills:
                    violations.append(
                        Violation(
                            code="SKILL_MISMATCH",
                            severity="HARD",
                            message=(
                                f"{emp.name} lacks required skill "
                                f"'{station_obj.required_skill}' for station '{a.station}'"
                            ),
                            context={"employee_id": emp_id, "station": a.station},
                        )
                    )

            # overlap & rest (use global minutes so cross-day works)
            current_start_global = a.day_index * MINUTES_PER_DAY + a.start_minute
            current_end_global = a.day_index * MINUTES_PER_DAY + a.end_minute

            if prev_end_global is not None:
                if current_start_global < prev_end_global:
                    violations.append(
                        Violation(
                            code="OVERLAP",
                            severity="HARD",
                            message=(
                                f"{emp.name} has overlapping shifts between "
                                f"day {prev_day} and {a.day_index}"
                            ),
                            context={"employee_id": emp_id},
                        )
                    )
                rest_hours = (current_start_global - prev_end_global) / 60.0
                if rest_hours < min_rest_hours:
                    violations.append(
                        Violation(
                            code="REST_PERIOD",
                            severity="HARD",
                            message=(
                                f"{emp.name} has only {rest_hours:.1f}h rest "
                                f"(< {min_rest_hours}h)"
                            ),
                            context={
                                "employee_id": emp_id,
                                "rest_hours": rest_hours,
                            },
                        )
                    )

            prev_end_global = current_end_global
            prev_day = a.day_index

    return violations


# ---------------------------------------------------------------------
# Simple manual test when running this file directly
# ---------------------------------------------------------------------
if __name__ == "__main__":
    store = StoreConfig(
        name="Demo McD",
        opening_time=hm_to_minutes("06:30"),
        closing_time=hm_to_minutes("23:00"),
        stations={
            "KITCHEN": Station(name="KITCHEN", required_skill="KITCHEN_SKILL"),
            "COUNTER": Station(name="COUNTER", required_skill="COUNTER_SKILL"),
        },
    )

    emp1 = Employee(
        id="e1",
        name="Alice",
        contract_type=ContractType.FULL_TIME,
        skills=["KITCHEN_SKILL"],
        availability=[
            AvailabilityWindow(
                day_index=d,
                start_minute=hm_to_minutes("06:30"),
                end_minute=hm_to_minutes("15:00"),
            )
            for d in range(14)
        ],
    )

    emp2 = Employee(
        id="e2",
        name="Bob",
        contract_type=ContractType.CASUAL,
        skills=["COUNTER_SKILL"],
        availability=[
            AvailabilityWindow(
                day_index=d,
                start_minute=hm_to_minutes("10:00"),
                end_minute=hm_to_minutes("18:00"),
            )
            for d in range(14)
        ],
    )

    # Build a deliberately bad roster to see the violations
    roster = Roster(
        assignments=[
            # Alice: valid 8h shift each day of week 0, but exceeds weekly max
            *[
                ShiftAssignment(
                    "e1",
                    day_index=d,
                    start_minute=hm_to_minutes("07:00"),
                    end_minute=hm_to_minutes("15:00"),
                    station="KITCHEN",
                )
                for d in range(7)
            ],
            # Bob: too short shift, wrong station/skill
            ShiftAssignment(
                "e2",
                day_index=0,
                start_minute=hm_to_minutes("11:00"),
                end_minute=hm_to_minutes("13:00"),
                station="KITCHEN",
            ),
        ]
    )

    employees = {emp1.id: emp1, emp2.id: emp2}

    vios = check_constraints(roster, employees, store)
    for v in vios:
        print(f"[{v.severity}] {v.code}: {v.message}")
