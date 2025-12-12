# test_optimizer_agent.py

from mcd_mas.agent_employee import EmployeeAgent
from mcd_mas.agent_store_demand import StoreDemandAgent
from mcd_mas.agent_scheduler import SchedulerAgent
from mcd_mas.agent_constraints import ConstraintAgent
from mcd_mas.agent_optimizer import OptimiserAgent

from mcd_mas.data_structures import (
    StoreConfig,
    Station,
    hm_to_minutes,
    minutes_to_hm,
)


# ----------------------------------------------------------
# Build store config (CBD full-station store)
# ----------------------------------------------------------
def build_store_config() -> StoreConfig:
    return StoreConfig(
        name="Store_1",
        opening_time=hm_to_minutes("06:30"),
        closing_time=hm_to_minutes("23:00"),
        stations={
            "KITCHEN": Station("KITCHEN", required_skill="KITCHEN_SKILL"),
            "COUNTER": Station("COUNTER", required_skill="COUNTER_SKILL"),
            "MCCAFE": Station("MCCAFE", required_skill="MCCAFE_SKILL"),
            "DESSERT": Station("DESSERT", required_skill="DESSERT_SKILL"),
            "OFFLINE_DESSERT": Station("OFFLINE_DESSERT", required_skill="OFFLINE_DESSERT_SKILL"),
        },
    )


# ----------------------------------------------------------
# Main Test
# ----------------------------------------------------------
def main():

    print("\n=== 1. Loading Employees ===")
    emp_agent = EmployeeAgent(path="employee_availability_2weeks.xlsx")
    employees = emp_agent.load_employees()
    print(f"Loaded {len(employees)} employees.\n")

    print("=== 2. Loading Store Demand ===")
    store_cfg = build_store_config()
    demand_agent = StoreDemandAgent(
        store_config=store_cfg,
        demand_csv="store_structure_staff_estimate.csv",
        store_location_type="CBD",
    )
    print("Demand loaded.\n")

    print("=== 3. Building Initial Roster (Greedy Scheduler) ===")
    scheduler = SchedulerAgent()
    roster_initial = scheduler.build_initial_roster(
        store=store_cfg,
        employees=employees,
        demand_agent=demand_agent,
        num_days=14,
    )
    print(f"Initial roster built. Total assignments = {len(roster_initial.assignments)}\n")

    print("=== 4. Constraint Check BEFORE Optimisation ===")
    validator = ConstraintAgent()
    violations_before = validator.validate(
        roster=roster_initial,
        employees=employees,
        store=store_cfg,
    )
    print(f"Violations BEFORE optimisation: {len(violations_before)}")
    soft_before = [v for v in violations_before if v.severity == "SOFT"]
    hard_before = [v for v in violations_before if v.severity == "HARD"]
    print(f"  HARD: {len(hard_before)}   SOFT: {len(soft_before)}\n")

    # Show first few violations
    for v in violations_before[:10]:
        print(f"[{v.code}] {v.severity}: {v.message}")

    print("\n=== 5. Running Optimiser (Filler Shifts) ===")
    optimiser = OptimiserAgent()
    roster_optimised = optimiser.add_filler_shifts(
        roster=roster_initial,
        employees=employees,
        store=store_cfg,
        num_days=14,
    )
    print(f"Optimisation complete. Total assignments = {len(roster_optimised.assignments)}\n")

    print("=== 6. Constraint Check AFTER Optimisation ===")
    violations_after = validator.validate(
        roster=roster_optimised,
        employees=employees,
        store=store_cfg,
    )
    print(f"Violations AFTER optimisation: {len(violations_after)}")
    soft_after = [v for v in violations_after if v.severity == "SOFT"]
    hard_after = [v for v in violations_after if v.severity == "HARD"]
    print(f"  HARD: {len(hard_after)}   SOFT: {len(soft_after)}\n")

    # Show first few
    for v in violations_after[:10]:
        print(f"[{v.code}] {v.severity}: {v.message}")

    # ----------------------------------------------------------
    # Show Day 0 Before & After
    # ----------------------------------------------------------
    print("\n=== Day 0 Assignments BEFORE ===")
    day0_before = [
        a for a in roster_initial.assignments if a.day_index == 0
    ]
    day0_before = sorted(day0_before, key=lambda x: (x.start_minute, x.station))

    for a in day0_before:
        emp = employees[a.employee_id]
        print(
            f"{a.station:<15} {emp.name:<20} "
            f"{minutes_to_hm(a.start_minute)}-{minutes_to_hm(a.end_minute)}"
        )

    print("\n=== Day 0 Assignments AFTER ===")
    day0_after = [
        a for a in roster_optimised.assignments if a.day_index == 0
    ]
    day0_after = sorted(day0_after, key=lambda x: (x.start_minute, x.station))

    for a in day0_after:
        emp = employees[a.employee_id]
        print(
            f"{a.station:<15} {emp.name:<20} "
            f"{minutes_to_hm(a.start_minute)}-{minutes_to_hm(a.end_minute)}"
        )

    print("\n=== Summary ===")
    print(f"Assignments before:  {len(roster_initial.assignments)}")
    print(f"Assignments after:   {len(roster_optimised.assignments)}")
    print(f"HARD violations before → after: {len(hard_before)} → {len(hard_after)}")
    print(f"SOFT violations before → after: {len(soft_before)} → {len(soft_after)}")
    print("\nDone.\n")


if __name__ == "__main__":
    main()
