# test_constraints_agent.py

from mcd_mas.agent_employee import EmployeeAgent
from mcd_mas.agent_store_demand import StoreDemandAgent
from mcd_mas.agent_scheduler import SchedulerAgent
from mcd_mas.agent_constraints import ConstraintAgent
from mcd_mas.data_structures import (
    StoreConfig,
    Station,
    hm_to_minutes,
)


def build_store_config() -> StoreConfig:
    """
    Build the single-store configuration with all stations and required skills.
    """
    store = StoreConfig(
        name="Store_1",
        opening_time=hm_to_minutes("06:30"),
        closing_time=hm_to_minutes("23:00"),
        stations={
            "KITCHEN": Station("KITCHEN", required_skill="KITCHEN_SKILL"),
            "COUNTER": Station("COUNTER", required_skill="COUNTER_SKILL"),
            "MCCAFE": Station("MCCAFE", required_skill="MCCAFE_SKILL"),
            "DESSERT": Station("DESSERT", required_skill="DESSERT_SKILL"),
            "OFFLINE_DESSERT": Station(
                "OFFLINE_DESSERT",
                required_skill="OFFLINE_DESSERT_SKILL"
            ),
        },
    )

    # Planner normally builds segments; for testing we attach manually:
    store.segments = [
        ("Morning", hm_to_minutes("06:30"), hm_to_minutes("11:00")),
        ("Lunch", hm_to_minutes("11:00"), hm_to_minutes("14:00")),
        ("Afternoon", hm_to_minutes("14:00"), hm_to_minutes("17:00")),
        ("Dinner", hm_to_minutes("17:00"), hm_to_minutes("23:00")),
    ]

    return store


def main():
    # -----------------------------
    # 1) Employees
    # -----------------------------
    emp_agent = EmployeeAgent(path="employee_availability_2weeks.xlsx")
    employees = emp_agent.load_employees()
    print(f"Loaded {len(employees)} employees\n")

    # -----------------------------
    # 2) Store + Demand Agent
    # -----------------------------
    store_cfg = build_store_config()

    demand_agent = StoreDemandAgent(
        store_config=store_cfg,
        demand_csv="store_structure_staff_estimate.csv",
        store_location_type="CBD",
    )

    # -----------------------------
    # 3) Scheduler
    # -----------------------------
    scheduler = SchedulerAgent()
    roster = scheduler.build_initial_roster(
        store=store_cfg,
        employees=employees,
        demand_agent=demand_agent,
        num_days=14,
    )

    # -----------------------------
    # 4) Constraint Agent
    # -----------------------------
    validator = ConstraintAgent()
    violations = validator.validate(roster, employees, store_cfg)

    print("\n=== Violations Found ===")
    for v in violations[:50]:
        print(f"[{v.code}] {v.severity}: {v.message}")

    print(f"\nTotal violations: {len(violations)}")


if __name__ == "__main__":
    main()
