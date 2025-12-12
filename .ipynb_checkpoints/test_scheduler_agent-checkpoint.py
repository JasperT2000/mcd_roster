# test_scheduler_agent.py  (in /Users/jasper/Desktop/mcd)

from mcd_mas.agent_employee import EmployeeAgent
from mcd_mas.agent_store_demand import StoreDemandAgent
from mcd_mas.agent_scheduler import SchedulerAgent
from mcd_mas.data_structures import (
    StoreConfig,
    Station,
    hm_to_minutes,
    minutes_to_hm,
)


def build_store_config() -> StoreConfig:
    """
    Builds Store_1 config with all stations + required skills.
    Matches our demand CSV.
    """
    return StoreConfig(
        name="Store_1",
        opening_time=hm_to_minutes("06:30"),
        closing_time=hm_to_minutes("23:00"),
        stations={
            "KITCHEN": Station("KITCHEN", required_skill="KITCHEN_SKILL"),
            "COUNTER": Station("COUNTER", required_skill="COUNTER_SKILL"),
            "MCCAFE": Station("MCCAFE", required_skill="MCCAFE_SKILL"),
            "DESSERT": Station("DESSERT", required_skill="DESSERT_SKILL"),
            "OFFLINE_DESSERT": Station(
                "OFFLINE_DESSERT", required_skill="OFFLINE_DESSERT_SKILL"
            ),
        },
    )


def main():
    # -----------------------------
    # 1) Employees (Agent 1)
    # -----------------------------
    emp_agent = EmployeeAgent(path="employee_availability_2weeks.xlsx")
    employees = emp_agent.load_employees()
    print(f"\nLoaded {len(employees)} employees.\n")

    # -----------------------------
    # 2) Store + Demand (Agent 2)
    # -----------------------------
    store_cfg = build_store_config()

    demand_agent = StoreDemandAgent(
        store_config=store_cfg,
        demand_csv="store_structure_staff_estimate.csv",
        store_location_type="CBD",  # influences Peak vs Normal
    )

    # -----------------------------
    # 3) Scheduler (Agent 3)
    # -----------------------------
    scheduler = SchedulerAgent()
    roster = scheduler.build_initial_roster(
        store=store_cfg,
        employees=employees,
        demand_agent=demand_agent,
        num_days=14,
    )

    # -----------------------------
    # 4) Display Day 0 assignments
    # -----------------------------
    print("\n=== Day 0 Assignments ===")
    day0 = [a for a in roster.assignments if a.day_index == 0]
    day0_sorted = sorted(day0, key=lambda x: (x.start_minute, x.station))

    for a in day0_sorted:
        emp = employees[a.employee_id]
        print(
            f"{a.station:<15} {emp.name:<22} "
            f"{minutes_to_hm(a.start_minute)}-{minutes_to_hm(a.end_minute)}"
        )

    print(f"\nTotal assignments across 14 days: {len(roster.assignments)}\n")


if __name__ == "__main__":
    main()
