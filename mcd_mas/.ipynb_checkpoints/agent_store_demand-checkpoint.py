# mcd_mas/agent_store_demand.py

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Dict, Tuple, List
import pandas as pd

from .data_structures import hm_to_minutes, StoreConfig


@dataclass
class StoreDemandAgent:
    store_config: StoreConfig
    demand_csv: str
    store_location_type: str  # "CBD" or "SUBURBAN"

    _baseline: Dict[str, Dict[str, int]] = field(default_factory=dict, init=False)
    _demand_2weeks: Dict[int, Dict[str, Dict]] = field(default_factory=dict, init=False)

    # ------------------------------------------------------------
    # Load baseline demand from CSV
    # ------------------------------------------------------------
    def _load_baseline(self) -> Dict[str, Dict[str, int]]:
        if self._baseline:
            return self._baseline

        df = pd.read_csv(self.demand_csv)
        df = df[df["store_id"].astype(str) == str(self.store_config.name)]

        if df.empty:
            raise ValueError(f"No demand rows found for store_id={self.store_config.name}")

        baseline = {}
        for _, row in df.iterrows():
            period = row["period_type"]
            baseline[period] = {
                "KITCHEN": int(row.get("kitchen_staff", 0)),
                "COUNTER": int(row.get("counter_staff", 0)),
                "MCCAFE": int(row.get("mccafe_staff", 0)),
                "DESSERT": int(row.get("dessert_station_staff", 0)),
                "OFFLINE_DESSERT": int(row.get("offline_dessert_station_staff", 0)),
            }

        self._baseline = baseline
        return baseline

    # ------------------------------------------------------------
    def stations_for_store(self) -> List[str]:
        if self.store_location_type.upper() == "CBD":
            return ["KITCHEN", "COUNTER", "MCCAFE", "DESSERT", "OFFLINE_DESSERT"]

        if self.store_location_type.upper() == "SUBURBAN":
            return ["KITCHEN", "COUNTER"]

        return ["KITCHEN", "COUNTER"]

    # ------------------------------------------------------------
    def _segments(self) -> List[Tuple[str, int, int]]:
        O = self.store_config.opening_time
        C = self.store_config.closing_time

        l1 = hm_to_minutes("11:00")
        l2 = hm_to_minutes("14:00")
        d1 = hm_to_minutes("17:00")

        def clamp(t):
            return max(O, min(C, t))

        parts = [
            ("Morning", O, l1),
            ("Lunch", l1, l2),
            ("Afternoon", l2, d1),
            ("Dinner", d1, C),
        ]

        segs = []
        for name, s, e in parts:
            s2, e2 = clamp(s), clamp(e)
            if e2 - s2 >= 60:
                segs.append((name, s2, e2))

        return segs

    # ------------------------------------------------------------
    def classify_period(self, day: int, segment: str) -> str:
        is_weekend = day % 7 in (5, 6)

        if self.store_location_type.upper() == "CBD":
            if segment in ("Morning", "Lunch"):
                return "Peak"
            if is_weekend and segment == "Morning":
                return "Normal"
            return "Normal"

        if self.store_location_type.upper() == "SUBURBAN":
            if segment == "Dinner":
                return "Peak"
            if is_weekend and segment in ("Lunch", "Dinner"):
                return "Peak"
            return "Normal"

        return "Normal"

    # ------------------------------------------------------------
    def _generate_2week_demand(self) -> Dict[int, Dict[str, Dict]]:
        baseline = self._load_baseline()
        valid = self.stations_for_store()
        segments = self._segments()

        out = {}

        for day in range(14):
            day_map = {}

            for seg_name, s, e in segments:
                period = self.classify_period(day, seg_name)
                base = baseline.get(period, {})

                filtered = {st: base.get(st, 0) for st in valid}

                day_map[seg_name] = {
                    "period": period,
                    "start": s,
                    "end": e,
                    "demand": filtered,
                }

            out[day] = day_map

        return out

    # ------------------------------------------------------------
    def get_day_demands(self, day: int):
        if not self._demand_2weeks:
            self._demand_2weeks = self._generate_2week_demand()
        return self._demand_2weeks[day]

    # ------------------------------------------------------------
    # NEW: required by OrchestratorAgent
    # ------------------------------------------------------------
    def get_staffing_requirements(self, num_days: int = 14):
        """
        Returns:
        {
            day_index: { station: total_required_staff_for_day }
        }
        """
        if not self._demand_2weeks:
            self._demand_2weeks = self._generate_2week_demand()

        req = {}
        for day, segs in self._demand_2weeks.items():
            totals = {}
            for seg_name, seg_info in segs.items():
                for st, val in seg_info["demand"].items():
                    totals[st] = totals.get(st, 0) + val
            req[day] = totals

        return req
