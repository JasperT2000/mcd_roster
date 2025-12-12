from __future__ import annotations
from dataclasses import dataclass
from typing import List, Dict
import pandas as pd

from .data_structures import (
    Employee,
    AvailabilityWindow,
    ContractType,
    hm_to_minutes,
)

# Excel shift codes → time windows
SHIFT_CODE_WINDOWS = {
    "1F": ("06:30", "15:30"),
    "2F": ("14:00", "23:00"),
    "3F": ("08:00", "20:00"),
    "S":  ("06:30", "15:00"),
    "SC": ("11:00", "20:00"),
}


# --------------------------------------------------------------------
# Contract mapping
# --------------------------------------------------------------------
def _map_contract(t: str) -> ContractType:
    if not isinstance(t, str):
        return ContractType.CASUAL
    t = t.strip().lower()
    if "full" in t:
        return ContractType.FULL_TIME
    if "part" in t:
        return ContractType.PART_TIME
    return ContractType.CASUAL


# --------------------------------------------------------------------
# Skill inference – matches your Station column
# --------------------------------------------------------------------
def _map_skills(s: str) -> List[str]:
    if not isinstance(s, str):
        return []

    text = s.strip().lower()

    # Multi-Station McCafe → power users
    if "mc" in text:
        return [
            "MCCAFE_SKILL"
        ]

    if "kitchen" in text:
        return ["KITCHEN_SKILL"]

    if "counter" in text:
        return ["COUNTER_SKILL"]

    if "dessert" in text:
        return ["DESSERT_SKILL"]

    return []


# --------------------------------------------------------------------
# EmployeeAgent
# --------------------------------------------------------------------
@dataclass
class EmployeeAgent:
    path: str  # Excel file path

    def load_employees(self) -> Dict[str, Employee]:
        print(f"[EmployeeAgent] Reading availability file: {self.path}")
        df = pd.read_excel(self.path, engine="openpyxl")

        employees: Dict[str, Employee] = {}

        for idx, row in df.iterrows():
            raw_id = row.iloc[0]
            try:
                emp_id = str(int(raw_id))
            except Exception:
                continue

            name = str(row.iloc[1]).strip()
            contract_str = str(row.iloc[2]).strip()
            station_str = str(row.iloc[3]).strip()

            contract_type = _map_contract(contract_str)
            skills = _map_skills(station_str)

            if not skills:
                print(f"[WARN] Row {idx}: unknown skill for '{station_str}', skipping {emp_id}")
                continue

            availability: List[AvailabilityWindow] = []

            # 14 days: columns 4 → 17
            for day_idx in range(14):
                cell = row.iloc[4 + day_idx]

                if pd.isna(cell):
                    continue

                cell = str(cell).strip().upper()
                if cell in ("", "OFF", "/", "-"):
                    continue

                for code in cell.replace(" ", "").split("/"):
                    if code not in SHIFT_CODE_WINDOWS:
                        print(f"[WARN] Unknown shift code '{code}' for {emp_id}")
                        continue

                    s_str, e_str = SHIFT_CODE_WINDOWS[code]
                    availability.append(
                        AvailabilityWindow(
                            day_index=day_idx,
                            start_minute=hm_to_minutes(s_str),
                            end_minute=hm_to_minutes(e_str),
                        )
                    )

            employees[emp_id] = Employee(
                id=emp_id,
                name=name,
                contract_type=contract_type,
                skills=skills,
                availability=availability,
            )

        print(f"[EmployeeAgent] Successfully loaded {len(employees)} employees.")
        return employees
