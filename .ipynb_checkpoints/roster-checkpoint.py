from __future__ import annotations
from dataclasses import dataclass, field
from typing import List, Dict, Tuple, Optional
from enum import Enum

import pandas as pd

MINUTES_PER_DAY = 24 * 60


def hm_to_minutes(hm: str) -> int:
    h, m = map(int, hm.split(":"))
    return h * 60 + m


def minutes_to_hm(m: int) -> str:
    m = m % MINUTES_PER_DAY
    h = m // 60
    mm = m % 60
    return f"{h:02d}:{mm:02d}"


# -------------------------------------------------
# Core data structures
# -------------------------------------------------

class ContractType(str, Enum):
    FULL_TIME = "FULL_TIME"
    PART_TIME = "PART_TIME"
    CASUAL = "CASUAL"


@dataclass
class ContractLimits:
    min_week_hours: float
    max_week_hours: float
    min_shift_hours: float = 3.0


# Award-style limits (Option B)
DEFAULT_LIMITS: Dict[ContractType, ContractLimits] = {
    ContractType.FULL_TIME: ContractLimits(38, 45, 3),  # FT 38–45h
    ContractType.PART_TIME: ContractLimits(20, 30, 3),  # PT 20–30h
    ContractType.CASUAL: ContractLimits(0, 25, 3),      # Casual 0–25h
}


@dataclass
class AvailabilityWindow:
    day_index: int
    start_minute: int
    end_minute: int


@dataclass
class Employee:
    id: str
    name: str
    contract_type: ContractType
    skills: List[str]
    availability: List[AvailabilityWindow] = field(default_factory=list)
    is_manager: bool = False  # extension hook


@dataclass
class Station:
    name: str
    required_skill: Optional[str] = None  # e.g. "KITCHEN_SKILL"


@dataclass
class StoreConfig:
    name: str  # e.g. "Store_1"
    opening_time: int
    closing_time: int
    slot_minutes: int = 30
    stations: Dict[str, Station] = field(default_factory=dict)


@dataclass
class ShiftAssignment:
    employee_id: str
    day_index: int
    start_minute: int
    end_minute: int
    station: str

    @property
    def duration_minutes(self) -> int:
        return self.end_minute - self.start_minute


@dataclass
class Violation:
    code: str           # e.g. "REST", "MIN_WEEK"
    severity: str       # "HARD" / "SOFT"
    message: str
    context: Dict[str, object] = field(default_factory=dict)


@dataclass
class Roster:
    assignments: List[ShiftAssignment] = field(default_factory=list)

    def assignments_by_employee(self) -> Dict[str, List[ShiftAssignment]]:
        d: Dict[str, List[ShiftAssignment]] = {}
        for a in self.assignments:
            d.setdefault(a.employee_id, []).append(a)
        for v in d.values():
            v.sort(key=lambda x: (x.day_index, x.start_minute))
        return d


# -------------------------------------------------
# Helper functions
# -------------------------------------------------

def _weekly_hours(assignments: List[ShiftAssignment]) -> Dict[int, float]:
    week_hours: Dict[int, float] = {}
    for a in assignments:
        w = a.day_index // 7
        week_hours[w] = week_hours.get(w, 0.0) + a.duration_minutes / 60.0
    return week_hours


def is_available(emp: Employee, day: int, s: int, e: int) -> bool:
    return any(
        aw.day_index == day and s >= aw.start_minute and e <= aw.end_minute
        for aw in emp.availability
    )


def has_overlap(assignments: List[ShiftAssignment], emp_id: str, day: int, s: int, e: int) -> bool:
    new_start = day * MINUTES_PER_DAY + s
    new_end = day * MINUTES_PER_DAY + e
    for a in assignments:
        if a.employee_id != emp_id:
            continue
        cur_start = a.day_index * MINUTES_PER_DAY + a.start_minute
        cur_end = a.day_index * MINUTES_PER_DAY + a.end_minute
        if not (new_end <= cur_start or new_start >= cur_end):
            return True
    return False


# -------------------------------------------------
# Demand config (loaded from CSV)
# -------------------------------------------------

DEMAND_CONFIG: Dict[str, Dict[str, Dict[str, int]]] = {}  # filled by loader


def get_demand(store: StoreConfig, period_type: str, station_name: str) -> int:
    return DEMAND_CONFIG.get(store.name, {}).get(period_type, {}).get(station_name, 0)


def load_store_demand(csv_path: str, store_id: str) -> Dict[str, Dict[str, Dict[str, int]]]:
    """
    Expects columns similar to:
    store_id, store_location_type, period_type,
    kitchen_staff, counter_staff, mccafe_staff,
    dessert_station_staff, offline_dessert_station_staff
    """
    df = pd.read_csv(csv_path)
    df = df[df["store_id"] == store_id]

    out: Dict[str, Dict[str, Dict[str, int]]] = {}
    for _, row in df.iterrows():
        period = row["period_type"]  # "Normal" / "Peak"
        if period not in out:
            out[period] = {}
        out[period]["KITCHEN"] = int(row.get("kitchen_staff", 0))
        out[period]["COUNTER"] = int(row.get("counter_staff", 0))
        out[period]["MCCAFE"] = int(row.get("mccafe_staff", 0))
        out[period]["DESSERT"] = int(row.get("dessert_station_staff", 0))
        out[period]["OFFLINE_DESSERT"] = int(row.get("offline_dessert_station_staff", 0))

    return {store_id: out}


# -------------------------------------------------
# Close → Open prevention
# -------------------------------------------------

def last_shift_previous_day(assignments: List[ShiftAssignment], emp_id: str, day: int) -> Optional[ShiftAssignment]:
    if day <= 0:
        return None
    prev_shifts = [a for a in assignments if a.employee_id == emp_id and a.day_index == day - 1]
    if not prev_shifts:
        return None
    return max(prev_shifts, key=lambda x: x.end_minute)


# -------------------------------------------------
# Segments: Morning / Lunch / Afternoon / Dinner
# -------------------------------------------------

def shift_segments(store: StoreConfig) -> List[Tuple[str, int, int, str]]:
    segs: List[Tuple[str, int, int, str]] = []

    O = store.opening_time
    C = store.closing_time
    l1 = hm_to_minutes("11:00")
    l2 = hm_to_minutes("14:00")
    d1 = hm_to_minutes("17:00")

    def clamp(t: int) -> int:
        return max(O, min(C, t))

    parts = [
        ("Morning", O, l1, "Normal"),
        ("Lunch", l1, l2, "Peak"),
        ("Afternoon", l2, d1, "Normal"),
        ("Dinner", d1, C, "Peak"),
    ]

    for name, s, e, period in parts:
        s_c = clamp(s)
        e_c = clamp(e)
        if e_c - s_c >= 60:  # at least 1h
            segs.append((name, s_c, e_c, period))

    return segs


# -------------------------------------------------
# Constraint checker
#   HARD: REST, MAX_WEEK, MIN_SHIFT, AVAIL, SKILL, OVERLAP, MIN_WEEK (if possible)
#   SOFT: MIN_WEEK where physically impossible
# -------------------------------------------------

def check_constraints(
    roster: Roster,
    employees: Dict[str, Employee],
    store: StoreConfig,
    contract_limits: Dict[ContractType, ContractLimits] = DEFAULT_LIMITS,
    min_rest_hours: float = 10.0,
) -> List[Violation]:
    violations: List[Violation] = []
    by_emp = roster.assignments_by_employee()

    # Precompute max possible weekly hours from availability (clamped to store hours)
    possible_week_hours_by_emp: Dict[str, Dict[int, float]] = {}
    for emp_id, emp in employees.items():
        poss: Dict[int, float] = {}
        for aw in emp.availability:
            w = aw.day_index // 7
            eff_start = max(aw.start_minute, store.opening_time)
            eff_end = min(aw.end_minute, store.closing_time)
            if eff_end > eff_start:
                poss[w] = poss.get(w, 0.0) + (eff_end - eff_start) / 60.0
        possible_week_hours_by_emp[emp_id] = poss

    # Now evaluate each employee (even if they never got assigned)
    for emp_id, emp in employees.items():
        limits = contract_limits[emp.contract_type]
        assigns = by_emp.get(emp_id, [])
        week_hours = _weekly_hours(assigns)
        possible = possible_week_hours_by_emp.get(emp_id, {})

        # Weekly hours HARD/SOFT classification
        weeks = set(week_hours.keys()) | set(possible.keys())
        for w in weeks:
            hours = week_hours.get(w, 0.0)
            max_possible = possible.get(w, 0.0)

            # MIN_WEEK:
            if hours < limits.min_week_hours - 1e-6:
                # If physically possible to hit min_week → HARD
                if max_possible >= limits.min_week_hours - 1e-6:
                    violations.append(
                        Violation(
                            "MIN_WEEK",
                            "HARD",
                            f"{emp.name}: {hours:.1f}h < {limits.min_week_hours}h in week {w}",
                            {
                                "employee_id": emp_id,
                                "week": w,
                                "hours": hours,
                                "possible_hours": max_possible,
                                "min_required": limits.min_week_hours,
                            },
                        )
                    )
                else:
                    # Physically impossible to hit min_week → SOFT unavoidable
                    violations.append(
                        Violation(
                            "MIN_WEEK",
                            "SOFT",
                            f"{emp.name}: {hours:.1f}h < {limits.min_week_hours}h in week {w} "
                            f"(max possible {max_possible:.1f}h)",
                            {
                                "employee_id": emp_id,
                                "week": w,
                                "hours": hours,
                                "possible_hours": max_possible,
                                "min_required": limits.min_week_hours,
                            },
                        )
                    )

            # MAX_WEEK always HARD
            if hours > limits.max_week_hours + 1e-6:
                violations.append(
                    Violation(
                        "MAX_WEEK",
                        "HARD",
                        f"{emp.name}: {hours:.1f}h > {limits.max_week_hours}h in week {w}",
                        {"employee_id": emp_id, "week": w, "hours": hours},
                    )
                )

        # Per-shift checks
        prev_end_global: Optional[int] = None
        prev_day: Optional[int] = None

        for a in assigns:
            # min shift length (HARD)
            if a.duration_minutes < limits.min_shift_hours * 60:
                violations.append(
                    Violation(
                        "MIN_SHIFT",
                        "HARD",
                        f"{emp.name} has shift shorter than {limits.min_shift_hours}h",
                        {"employee_id": emp_id, "day": a.day_index},
                    )
                )

            # availability (HARD)
            if not is_available(emp, a.day_index, a.start_minute, a.end_minute):
                violations.append(
                    Violation(
                        "AVAIL",
                        "HARD",
                        f"{emp.name} assigned outside availability on day {a.day_index}",
                        {"employee_id": emp_id, "day": a.day_index},
                    )
                )

            # skill (HARD)
            station = store.stations[a.station]
            if station.required_skill and station.required_skill not in emp.skills:
                violations.append(
                    Violation(
                        "SKILL",
                        "HARD",
                        f"{emp.name} lacks required skill {station.required_skill} for {a.station}",
                        {"employee_id": emp_id, "station": a.station},
                    )
                )

            # overlap + rest (HARD)
            cs = a.day_index * MINUTES_PER_DAY + a.start_minute
            ce = a.day_index * MINUTES_PER_DAY + a.end_minute

            if prev_end_global is not None:
                # overlap
                if cs < prev_end_global:
                    violations.append(
                        Violation(
                            "OVERLAP",
                            "HARD",
                            f"{emp.name} has overlapping shifts",
                            {"employee_id": emp_id},
                        )
                    )
                # rest only when day changes
                if a.day_index != prev_day:
                    rest = (cs - prev_end_global) / 60.0
                    if rest < min_rest_hours:
                        violations.append(
                            Violation(
                                "REST",
                                "HARD",
                                f"{emp.name} rest {rest:.1f}h < {min_rest_hours}h",
                                {"employee_id": emp_id, "rest_hours": rest},
                            )
                        )

            prev_end_global = ce
            prev_day = a.day_index

    return violations


# -------------------------------------------------
# Initial greedy scheduler (demand + constraints)
# -------------------------------------------------

def generate_initial_roster(
    store: StoreConfig,
    employees: Dict[str, Employee],
    contract_limits: Dict[ContractType, ContractLimits] = DEFAULT_LIMITS,
    num_days: int = 14,
) -> Roster:
    assignments: List[ShiftAssignment] = []
    week_hours: Dict[str, Dict[int, float]] = {eid: {0: 0.0, 1: 0.0} for eid in employees}
    total_hours: Dict[str, float] = {eid: 0.0 for eid in employees}
    segments = shift_segments(store)

    for day in range(num_days):
        w = day // 7
        for _, s, e, period in segments:
            shift_hours = (e - s) / 60.0
            for station_name, station in store.stations.items():
                required = get_demand(store, period, station_name)
                if required <= 0:
                    continue

                for _ in range(required):
                    candidates: List[str] = []
                    priority: List[str] = []

                    for eid, emp in employees.items():
                        limits = contract_limits[emp.contract_type]

                        # skill
                        if station.required_skill and station.required_skill not in emp.skills:
                            continue
                        # availability
                        if not is_available(emp, day, s, e):
                            continue
                        # overlap (we allow multiple segments but continuous)
                        if has_overlap(assignments, eid, day, s, e):
                            continue
                        # close→open prevention for opening shift
                        if day > 0 and s == store.opening_time:
                            prev = last_shift_previous_day(assignments, eid, day)
                            if prev is not None:
                                prev_end = (day - 1) * MINUTES_PER_DAY + prev.end_minute
                                curr_start = day * MINUTES_PER_DAY + s
                                rest = (curr_start - prev_end) / 60.0
                                if rest < 10.0:
                                    continue
                        # weekly max
                        if week_hours[eid][w] + shift_hours > limits.max_week_hours + 1e-6:
                            continue

                        candidates.append(eid)
                        if week_hours[eid][w] + 1e-6 < limits.min_week_hours:
                            priority.append(eid)

                    if not candidates:
                        # nobody feasible → understaff this slot
                        continue

                    pool = priority if priority else candidates
                    chosen = min(pool, key=lambda x: total_hours[x])

                    assignments.append(
                        ShiftAssignment(
                            employee_id=chosen,
                            day_index=day,
                            start_minute=s,
                            end_minute=e,
                            station=station_name,
                        )
                    )
                    week_hours[chosen][w] += shift_hours
                    total_hours[chosen] += shift_hours

    return Roster(assignments=assignments)


# -------------------------------------------------
# Coverage report (demand vs assigned)
# -------------------------------------------------

def coverage_report(roster: Roster, store: StoreConfig) -> List[Dict[str, object]]:
    segments = shift_segments(store)
    report: List[Dict[str, object]] = []

    if not roster.assignments:
        return report

    max_day = max(a.day_index for a in roster.assignments)
    num_days = max_day + 1

    for day in range(num_days):
        for seg_name, s, e, period in segments:
            for station_name in store.stations.keys():
                required = get_demand(store, period, station_name)
                assigned = sum(
                    1
                    for a in roster.assignments
                    if a.day_index == day
                    and a.station == station_name
                    and a.start_minute == s
                    and a.end_minute == e
                )
                diff = assigned - required
                coverage_pct = (assigned / required * 100.0) if required > 0 else 100.0

                report.append(
                    {
                        "day": day,
                        "segment": seg_name,
                        "period": period,
                        "station": station_name,
                        "required": required,
                        "assigned": assigned,
                        "difference": diff,
                        "coverage_pct": round(coverage_pct, 1),
                    }
                )
    return report


# -------------------------------------------------
# Employee loader from employee_availability_2weeks.xlsx
# -------------------------------------------------

SHIFT_CODE_WINDOWS = {
    "1F": ("06:30", "15:30"),
    "2F": ("14:00", "23:00"),
    "3F": ("08:00", "20:00"),
    "S": ("06:30", "15:00"),
    "SC": ("11:00", "20:00"),
}


def map_type_to_contract(t: str) -> ContractType:
    t_norm = t.strip().lower()
    if "full" in t_norm:
        return ContractType.FULL_TIME
    if "part" in t_norm:
        return ContractType.PART_TIME
    return ContractType.CASUAL


def map_station_to_skills(station: str) -> List[str]:
    s = station.strip().lower()
    if "multi" in s:
        return ["KITCHEN_SKILL", "COUNTER_SKILL", "MCCAFE_SKILL", "DESSERT_SKILL"]
    if "kitchen" in s:
        return ["KITCHEN_SKILL"]
    if "counter" in s:
        return ["COUNTER_SKILL"]
    if "mccafe" in s:
        return ["MCCAFE_SKILL"]
    if "offline" in s and "dessert" in s:
        return ["OFFLINE_DESSERT_SKILL"]
    if "dessert" in s:
        return ["DESSERT_SKILL"]
    return []


def load_employees_from_availability(xlsx_path: str) -> Dict[str, Employee]:
    df = pd.read_excel(xlsx_path, engine="openpyxl")
    employees: Dict[str, Employee] = {}

    for _, row in df.iterrows():
        emp_id_raw = row.iloc[0]
        try:
            emp_id = str(int(emp_id_raw))
        except Exception:
            continue

        name = str(row.iloc[1])
        type_str = str(row.iloc[2])
        station_str = str(row.iloc[3])

        contract_type = map_type_to_contract(type_str)
        skills = map_station_to_skills(station_str)
        if not skills:
            continue

        availability: List[AvailabilityWindow] = []

        for day_index in range(14):
            cell = row.iloc[4 + day_index]
            if pd.isna(cell):
                continue
            codes_str = str(cell).strip()
            if not codes_str or codes_str in ("/", "-", "OFF"):
                continue

            for code in codes_str.replace(" ", "").split("/"):
                code_u = code.upper()
                if code_u not in SHIFT_CODE_WINDOWS:
                    continue
                start_str, end_str = SHIFT_CODE_WINDOWS[code_u]
                availability.append(
                    AvailabilityWindow(
                        day_index=day_index,
                        start_minute=hm_to_minutes(start_str),
                        end_minute=hm_to_minutes(end_str),
                    )
                )

        employees[emp_id] = Employee(
            id=emp_id,
            name=name,
            contract_type=contract_type,
            skills=skills,
            availability=availability,
        )

    return employees


# -------------------------------------------------
# Multi-agent wrappers
# -------------------------------------------------

@dataclass
class PlannerAgent:
    store: StoreConfig

    def plan(self) -> Dict[str, object]:
        print("[PlannerAgent] Planning store segments based on opening hours...")
        segments = shift_segments(self.store)
        print(f"[PlannerAgent] Planned {len(segments)} segments per day.")
        return {"segments": segments, "store": self.store}


@dataclass
class SchedulerAgent:
    def schedule(
        self,
        plan: Dict[str, object],
        employees: Dict[str, Employee],
        num_days: int = 14,
    ) -> Roster:
        store = plan["store"]
        print("[SchedulerAgent] Generating initial roster...")
        roster = generate_initial_roster(store, employees, DEFAULT_LIMITS, num_days=num_days)
        print("[SchedulerAgent] Initial roster created.")
        return roster


@dataclass
class HardConstraintAgent:
    def validate(self, roster: Roster, employees: Dict[str, Employee], store: StoreConfig) -> Tuple[List[Violation], List[Violation]]:
        all_violations = check_constraints(roster, employees, store)
        hard = [v for v in all_violations if v.severity == "HARD"]
        return hard, all_violations  # (hard only, all)


@dataclass
class CoverageAgent:
    store: StoreConfig

    def analyse(self, roster: Roster) -> List[Dict[str, object]]:
        print("[CoverageAgent] Analysing coverage vs demand...")
        rep = coverage_report(roster, self.store)
        print(f"[CoverageAgent] Coverage report has {len(rep)} rows.")
        return rep


@dataclass
class SoftScore:
    coverage_score: float
    fairness_score: float
    total_score: float
    details: Dict[str, object]


@dataclass
class SoftConstraintAgent:
    def score(self, roster: Roster, employees: Dict[str, Employee], coverage: List[Dict[str, object]]) -> SoftScore:
        if not coverage:
            coverage_score = 0.0
        else:
            coverage_score = sum(row["coverage_pct"] for row in coverage) / len(coverage)

        emp_hours: Dict[str, float] = {}
        for a in roster.assignments:
            emp_hours[a.employee_id] = emp_hours.get(a.employee_id, 0.0) + a.duration_minutes / 60.0
        if emp_hours:
            hours_list = list(emp_hours.values())
            avg = sum(hours_list) / len(hours_list)
            var = sum((h - avg) ** 2 for h in hours_list) / len(hours_list)
            std = var ** 0.5
            fairness_score = max(0.0, 100.0 - std * 5.0)
        else:
            fairness_score = 0.0

        total_score = 0.6 * coverage_score + 0.4 * fairness_score

        return SoftScore(
            coverage_score=round(coverage_score, 1),
            fairness_score=round(fairness_score, 1),
            total_score=round(total_score, 1),
            details={"hours": emp_hours},
        )


# -------------------------------------------------
# Violation & Optimiser agents (verbose, streaming)
# -------------------------------------------------

@dataclass
class ViolationAgent:
    optimisable_codes: Tuple[str, ...] = (
        "REST",
        "MAX_WEEK",
        "MIN_SHIFT",
        "AVAIL",
        "SKILL",
        "OVERLAP",
        "MIN_WEEK",  # Only those classified as HARD reach here
    )

    def classify(self, hard_violations: List[Violation]) -> Tuple[List[Violation], List[Violation]]:
        optimisable = []
        non_optimisable = []
        print("[ViolationAgent] Classifying hard violations...")
        for v in hard_violations:
            if v.code in self.optimisable_codes:
                optimisable.append(v)
                print(f"[ViolationAgent]  → Optimisable: {v.code} - {v.message}")
            else:
                non_optimisable.append(v)
                print(f"[ViolationAgent]  → Non-optimisable: {v.code} - {v.message}")
        return optimisable, non_optimisable


@dataclass
class OptimiserAgent:
    def _compute_week_hours(self, roster: Roster) -> Dict[str, Dict[int, float]]:
        by_emp = roster.assignments_by_employee()
        week_hours: Dict[str, Dict[int, float]] = {}
        for emp_id, assigns in by_emp.items():
            week_hours[emp_id] = _weekly_hours(assigns)
        return week_hours

    def try_fix(self, roster: Roster, violation: Violation,
                employees: Dict[str, Employee], store: StoreConfig) -> Tuple[bool, Roster]:
        print(f"[Optimiser] Attempting fix for {violation.code}: {violation.message}")

        if violation.code == "MIN_WEEK":
            return self._fix_min_week(roster, violation, employees, store)
        else:
            print(f"[Optimiser] No automatic fix implemented for violation type {violation.code} yet.")
            return False, roster

    def _fix_min_week(self, roster: Roster, violation: Violation,
                      employees: Dict[str, Employee], store: StoreConfig) -> Tuple[bool, Roster]:
        ctx = violation.context
        target_id = ctx.get("employee_id")
        week = ctx.get("week")
        if target_id is None or week is None:
            print("[Optimiser] MIN_WEEK violation missing context; cannot fix.")
            return False, roster

        target_emp = employees[target_id]
        limits = DEFAULT_LIMITS[target_emp.contract_type]

        # Recompute week hours
        by_emp = roster.assignments_by_employee()
        week_hours = self._compute_week_hours(roster)
        target_hours = week_hours.get(target_id, {}).get(week, 0.0)
        needed = limits.min_week_hours - target_hours
        if needed <= 0:
            print("[Optimiser] Target employee already meets minimum week hours.")
            return False, roster

        print(f"[Optimiser] {target_emp.name} needs {needed:.1f} more hours in week {week}.")

        # Try to steal/reassign a shift within this week from others to target
        candidates: List[ShiftAssignment] = [
            a for a in roster.assignments
            if a.day_index // 7 == week and a.employee_id != target_id
        ]

        # Sort by longest shifts first (close the gap faster)
        candidates.sort(key=lambda a: a.duration_minutes, reverse=True)

        for a in candidates:
            other_id = a.employee_id
            other_emp = employees[other_id]
            other_limits = DEFAULT_LIMITS[other_emp.contract_type]
            shift_hours = a.duration_minutes / 60.0

            # Check target feasibility
            if not is_available(target_emp, a.day_index, a.start_minute, a.end_minute):
                continue
            if has_overlap(roster.assignments, target_id, a.day_index, a.start_minute, a.end_minute):
                continue
            station = store.stations[a.station]
            if station.required_skill and station.required_skill not in target_emp.skills:
                continue

            # Check rest constraint for target
            # We do a local check by simulating adding this shift
            tmp_assignments = roster.assignments.copy()
            tmp_assignments.append(
                ShiftAssignment(
                    employee_id=target_id,
                    day_index=a.day_index,
                    start_minute=a.start_minute,
                    end_minute=a.end_minute,
                    station=a.station,
                )
            )
            tmp_roster = Roster(assignments=tmp_assignments)
            # Run constraint check only for target to avoid global slowdown
            tmp_violations = check_constraints(tmp_roster, {target_id: target_emp}, store)
            if any(v.severity == "HARD" for v in tmp_violations):
                continue

            # Check weekly hours for target after adding
            t_week_hours = week_hours.get(target_id, {}).get(week, 0.0)
            if t_week_hours + shift_hours > limits.max_week_hours + 1e-6:
                continue

            # Check donor (other) hours won't go below their own MIN_WEEK if they are FT/PT and possible
            o_week_hours = week_hours.get(other_id, {}).get(week, 0.0)
            new_o_hours = o_week_hours - shift_hours
            o_limits = other_limits

            # Rough possible hours approximation for other (sum of availability that week)
            poss_other: Dict[int, float] = {}
            for aw in other_emp.availability:
                w2 = aw.day_index // 7
                eff_start = max(aw.start_minute, store.opening_time)
                eff_end = min(aw.end_minute, store.closing_time)
                if eff_end > eff_start:
                    poss_other[w2] = poss_other.get(w2, 0.0) + (eff_end - eff_start) / 60.0
            poss_other_week = poss_other.get(week, 0.0)

            # If other COULD meet min and we make them fall below, don't steal from them
            if new_o_hours < o_limits.min_week_hours - 1e-6 and poss_other_week >= o_limits.min_week_hours - 1e-6:
                continue

            # All checks passed → perform reassignment
            print(
                f"[Optimiser] Reassigning shift on day {a.day_index} "
                f"{minutes_to_hm(a.start_minute)}-{minutes_to_hm(a.end_minute)} "
                f"at {a.station} from {other_emp.name} to {target_emp.name}."
            )

            a.employee_id = target_id  # mutate in place
            return True, roster

        print("[Optimiser] Could not find any suitable shift to reassign for MIN_WEEK.")
        return False, roster


# -------------------------------------------------
# Reporter Agent
# -------------------------------------------------

@dataclass
class ReporterAgent:
    def report(
        self,
        hard_violations: List[Violation],
        all_violations: List[Violation],
        soft_score: SoftScore,
        coverage: List[Dict[str, object]],
    ) -> None:
        print("\n=== MULTI-AGENT SUMMARY REPORT ===")

        hard_count = len(hard_violations)
        soft_violations = [v for v in all_violations if v.severity == "SOFT"]

        # Hard constraints
        if hard_count == 0:
            print("HardConstraintAgent: ✅ All HARD constraints satisfied (including contract mins where possible).")
        else:
            print("HardConstraintAgent: ❌ Remaining HARD constraint violations:")
            for v in hard_violations:
                print(f"  - [{v.code}] {v.message}")

        # Soft violations (e.g. MIN_WEEK impossible due to availability)
        if soft_violations:
            print("\nSoft / Unavoidable violations (e.g. contract mins impossible due to limited availability):")
            for v in soft_violations[:10]:
                print(f"  - [{v.code}] {v.message}")
            if len(soft_violations) > 10:
                print(f"  ... and {len(soft_violations) - 10} more")

        # Soft scores
        print(f"\nSoftConstraintAgent:")
        print(f"  Coverage score : {soft_score.coverage_score:.1f}/100")
        print(f"  Fairness score : {soft_score.fairness_score:.1f}/100")
        print(f"  Total soft score: {soft_score.total_score:.1f}/100")

        # Highlight top under-staffed segments
        under = [row for row in coverage if row["assigned"] < row["required"]]
        under_sorted = sorted(under, key=lambda r: r["coverage_pct"]) if under else []

        print("\nCoverageAgent: Worst under-staffed segments (top 5):")
        if not under_sorted:
            print("  All segments fully covered (or no demand).")
        else:
            for row in under_sorted[:5]:
                print(
                    f"  Day {row['day']} {row['segment']} {row['station']}: "
                    f"required {row['required']}, assigned {row['assigned']} "
                    f"({row['coverage_pct']}% coverage)"
                )

        print("\nRecommendation:")
        if soft_score.coverage_score < 70:
            print(
                "  • Coverage is relatively low. Consider adjusting staffing patterns, "
                "using more part-timers on peak, or rebalancing across stations."
            )
        if soft_score.fairness_score < 70:
            print(
                "  • Fairness is relatively low. Some employees work significantly more hours "
                "than others. Consider swapping shifts to balance hours."
            )
        if soft_score.coverage_score >= 70 and soft_score.fairness_score >= 70:
            print("  • Soft constraints look reasonably satisfied for this roster.")


# -------------------------------------------------
# Optimisation loop
# -------------------------------------------------

def optimise_roster(
    roster: Roster,
    employees: Dict[str, Employee],
    store: StoreConfig,
    hard_agent: HardConstraintAgent,
    violation_agent: ViolationAgent,
    optimiser_agent: OptimiserAgent,
    max_iterations: int = 15,
) -> Tuple[Roster, List[Violation], List[Violation]]:
    """
    Verbose, streaming optimisation loop.
    Keeps iterating while there are optimisable HARD violations and
    the optimiser is able to apply fixes.
    """
    for iteration in range(max_iterations):
        hard_violations, all_violations = hard_agent.validate(roster, employees, store)
        soft_violations = [v for v in all_violations if v.severity == "SOFT"]

        print(f"\n[Loop] Iteration {iteration}: {len(hard_violations)} HARD, {len(soft_violations)} SOFT violations.")

        if not hard_violations:
            print("[Loop] No HARD violations detected. Stopping optimisation loop.")
            return roster, hard_violations, all_violations

        optimisable, non_optimisable = violation_agent.classify(hard_violations)

        if not optimisable:
            print("[Loop] No optimisable HARD violations. Stopping optimisation loop.")
            return roster, hard_violations, all_violations

        any_fix = False
        for v in optimisable:
            success, roster = optimiser_agent.try_fix(roster, v, employees, store)
            if success:
                print("[Loop] A fix was applied. Will re-check constraints in next iteration.")
                any_fix = True
                break
            else:
                print("[Loop] No fix applied for this violation; moving to next.")

        if not any_fix:
            print("[Loop] Could not apply any fix in this iteration. Stopping to avoid infinite loop.")
            break

    # final check
    hard_violations, all_violations = hard_agent.validate(roster, employees, store)
    return roster, hard_violations, all_violations


# -------------------------------------------------
# Orchestrator / demo entrypoint (single store)
# -------------------------------------------------

def run_multi_agent_demo(
    store_id: str = "Store_1",
    demand_csv: str = "store_structure_staff_estimate.csv",
    availability_xlsx: str = "employee_availability_2weeks.xlsx",
):
    global DEMAND_CONFIG

    DEMAND_CONFIG = load_store_demand(demand_csv, store_id)

    store = StoreConfig(
        name=store_id,
        opening_time=hm_to_minutes("06:30"),
        closing_time=hm_to_minutes("23:00"),
        stations={
            "KITCHEN": Station("KITCHEN", "KITCHEN_SKILL"),
            "COUNTER": Station("COUNTER", "COUNTER_SKILL"),
            "MCCAFE": Station("MCCAFE", "MCCAFE_SKILL"),
            "DESSERT": Station("DESSERT", "DESSERT_SKILL"),
            "OFFLINE_DESSERT": Station("OFFLINE_DESSERT", "OFFLINE_DESSERT_SKILL"),
        },
    )

    employees = load_employees_from_availability(availability_xlsx)
    print(f"Loaded {len(employees)} employees from {availability_xlsx}")

    planner = PlannerAgent(store=store)
    scheduler = SchedulerAgent()
    hard_validator = HardConstraintAgent()
    coverage_agent = CoverageAgent(store=store)
    soft_agent = SoftConstraintAgent()
    violation_agent = ViolationAgent()
    optimiser_agent = OptimiserAgent()
    reporter = ReporterAgent()

    plan = planner.plan()
    roster = scheduler.schedule(plan, employees, num_days=14)

    # Optimisation loop (verbose)
    roster, hard_violations, all_violations = optimise_roster(
        roster,
        employees,
        store,
        hard_validator,
        violation_agent,
        optimiser_agent,
        max_iterations=15,
    )

    print("\nSample Day 0 assignments:")
    for a in roster.assignments:
        if a.day_index == 0:
            print(
                f"  {a.station} {employees[a.employee_id].name} "
                f"{minutes_to_hm(a.start_minute)}-{minutes_to_hm(a.end_minute)}"
            )

    coverage = coverage_agent.analyse(roster)
    soft_score = soft_agent.score(roster, employees, coverage)

    reporter.report(hard_violations, all_violations, soft_score, coverage)


if __name__ == "__main__":
    run_multi_agent_demo()
