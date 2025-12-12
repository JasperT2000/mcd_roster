from __future__ import annotations
from dataclasses import dataclass, field
from typing import List, Dict, Optional
from enum import Enum

# ───────────────────────────────────────────────
# Global constants
# ───────────────────────────────────────────────

MINUTES_PER_DAY = 24 * 60


# ───────────────────────────────────────────────
# Time helpers
# ───────────────────────────────────────────────

def hm_to_minutes(hm: str) -> int:
    h, m = map(int, hm.split(":"))
    return h * 60 + m


def minutes_to_hm(m: int) -> str:
    m = m % MINUTES_PER_DAY
    h = m // 60
    mm = m % 60
    return f"{h:02d}:{mm:02d}"


# ───────────────────────────────────────────────
# Contract types & limits
# ───────────────────────────────────────────────

class ContractType(str, Enum):
    FULL_TIME = "FULL_TIME"
    PART_TIME = "PART_TIME"
    CASUAL = "CASUAL"


@dataclass
class ContractLimits:
    min_week_hours: float
    max_week_hours: float
    min_shift_hours: float = 3.0  # Award minimum


DEFAULT_LIMITS: Dict[ContractType, ContractLimits] = {
    ContractType.FULL_TIME: ContractLimits(38, 45, 3),
    ContractType.PART_TIME: ContractLimits(20, 30, 3),
    ContractType.CASUAL: ContractLimits(0, 25, 3),
}


# ───────────────────────────────────────────────
# Core entities
# ───────────────────────────────────────────────

@dataclass
class AvailabilityWindow:
    day_index: int          # 0–13
    start_minute: int       # minutes from midnight
    end_minute: int         # minutes from midnight


@dataclass
class Employee:
    id: str
    name: str
    contract_type: ContractType
    skills: List[str]                      # e.g. ["KITCHEN_SKILL"]
    availability: List[AvailabilityWindow] = field(default_factory=list)
    is_manager: bool = False


@dataclass
class Station:
    name: str
    required_skill: Optional[str] = None   # e.g. "KITCHEN_SKILL"


@dataclass
class StoreConfig:
    name: str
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
class Roster:
    assignments: List[ShiftAssignment] = field(default_factory=list)

    def assignments_by_employee(self) -> Dict[str, List[ShiftAssignment]]:
        grouped: Dict[str, List[ShiftAssignment]] = {}
        for a in self.assignments:
            grouped.setdefault(a.employee_id, []).append(a)
        for lst in grouped.values():
            lst.sort(key=lambda x: (x.day_index, x.start_minute))
        return grouped
