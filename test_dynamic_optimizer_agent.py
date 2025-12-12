# test_dynamic_optimizer_agent.py

import csv

from mcd_mas.agent_employee import EmployeeAgent
from mcd_mas.agent_store_demand import StoreDemandAgent
from mcd_mas.agent_scheduler_dynamic import DynamicSchedulerAgent
from mcd_mas.agent_optimizer import OptimiserAgent
from mcd_mas.agent_constraints import ConstraintAgent
from mcd_mas.agent_safety import SafetyAgent
from mcd_mas.agent_orchestrator import OrchestratorAgent

from mcd_mas.exporter import export_clean_schedule
from mcd_mas.ui_cli import CLIView

from mcd_mas.data_structures import (
    StoreConfig,
    Station,
    hm_to_minutes,
)


# ------------------------------------------------------------
# BUILD STORE CONFIG
# ------------------------------------------------------------
def build_store_config() -> StoreConfig:
    store = StoreConfig(
        name="Store_1",
        opening_time=hm_to_minutes("06:30"),
        closing_time=hm_to_minutes("23:00"),
        slot_minutes=30,
        stations={
            "KITCHEN": Station("KITCHEN", required_skill="KITCHEN_SKILL"),
            "COUNTER": Station("COUNTER", required_skill="COUNTER_SKILL"),
            "MCCAFE": Station("MCCAFE", required_skill="MCCAFE_SKILL"),
            "DESSERT": Station("DESSERT", required_skill="DESSERT_SKILL"),
            "OFFLINE_DESSERT": Station("OFFLINE_DESSERT", required_skill="OFFLINE_DESSERT_SKILL"),
        },
    )

    # Demand segments
    store.segments = [
        ("Morning", hm_to_minutes("06:30"), hm_to_minutes("11:00")),
        ("Lunch", hm_to_minutes("11:00"), hm_to_minutes("14:00")),
        ("Afternoon", hm_to_minutes("14:00"), hm_to_minutes("17:00")),
        ("Dinner", hm_to_minutes("17:00"), hm_to_minutes("23:00")),
    ]

    return store


# ------------------------------------------------------------
# MAIN PIPELINE
# ------------------------------------------------------------
def main():

    print("=== Running OrchestratorAgent ===")

    orchestrator = OrchestratorAgent(
        employee_agent=EmployeeAgent("employee_availability_2weeks.xlsx"),
        demand_agent=StoreDemandAgent(
            store_config=build_store_config(),
            demand_csv="store_structure_staff_estimate.csv",
            store_location_type="CBD",
        ),
        scheduler_agent=DynamicSchedulerAgent(),
        constraint_agent=ConstraintAgent(),
        optimizer_agent=OptimiserAgent(),
        safety_agent=SafetyAgent(),
    )

    (
        employees,
        initial_roster,
        final_roster,
        violations_before,
        violations_after,
        message_log,
    ) = orchestrator.run(num_days=14)

    # ------------------------------------------------------------
    # CLI UI
    # ------------------------------------------------------------

    cli = CLIView()
    cli.header()
    cli.summary(
    len(employees),
    len(initial_roster.assignments),
    len(final_roster.assignments),
)

    cli.violations(violations_after)

    # Show Day 0 summary + details
    cli.day_summary(final_roster, day=0)
    cli.day_details(final_roster, employees, day=0)

    # Show agent-to-agent message log
    cli.show_logs(message_log)

    # ------------------------------------------------------------
    # CSV EXPORT
    # ------------------------------------------------------------
    export_clean_schedule(final_roster, employees, "clean_schedule.csv")
    print("\n[INFO] clean_schedule.csv exported.")


if __name__ == "__main__":
    main()
