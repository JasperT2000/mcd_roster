# mcd_mas/agent_orchestrator.py

from dataclasses import dataclass
from typing import Dict, Tuple, List

from .data_structures import Roster, Employee, StoreConfig
from .agent_employee import EmployeeAgent
from .agent_store_demand import StoreDemandAgent
from .agent_scheduler_dynamic import DynamicSchedulerAgent
from .agent_optimizer import OptimiserAgent
from .agent_constraints import ConstraintAgent
from .agent_safety import SafetyAgent


@dataclass
class OrchestratorAgent:
    """
    Central controller for the MAS rostering pipeline.
    Handles the FULL workflow:

        1. Load employees
        2. Load demand profile
        3. Build initial roster
        4. Validate constraints
        5. Optimise roster (repair + topup)
        6. Final safety check
        7. Return everything to UI layer

    Produces a "message log" for the CLI UI.
    """

    employee_agent: EmployeeAgent
    demand_agent: StoreDemandAgent
    scheduler_agent: DynamicSchedulerAgent
    constraint_agent: ConstraintAgent
    optimizer_agent: OptimiserAgent
    safety_agent: SafetyAgent

    def run(self, num_days: int = 14):
        message_log: List[str] = []

        # ------------------------------------------------------------
        # 1. Load employees
        # ------------------------------------------------------------
        employees = self.employee_agent.load_employees()
        message_log.append(
            f"[INFO ] EmployeeAgent → Orchestrator | employees_loaded: {len(employees)}"
        )

        # ------------------------------------------------------------
        # 2. Load store demand (already held inside demand_agent)
        # ------------------------------------------------------------
        demand_profile = self.demand_agent.get_staffing_requirements()
        message_log.append(
            f"[INFO ] StoreDemandAgent → Orchestrator | demand_loaded for store: {self.demand_agent.store_config.name}"
        )

        # ------------------------------------------------------------
        # 3. Build initial schedule
        # ------------------------------------------------------------
        initial_roster = self.scheduler_agent.build_dynamic_roster(
            store=self.demand_agent.store_config,
            employees=employees,
            demand_agent=self.demand_agent,
            num_days=num_days,
        )
        message_log.append(
            f"[INFO ] SchedulerAgent → Orchestrator | initial_roster_built: {len(initial_roster.assignments)} assignments"
        )

        # ------------------------------------------------------------
        # 4. Constraint check BEFORE optimisation
        # ------------------------------------------------------------
        violations_before = self.constraint_agent.validate(
            initial_roster, employees, self.demand_agent.store_config
        )
        hard = len([v for v in violations_before if v.severity == "HARD"])
        soft = len([v for v in violations_before if v.severity == "SOFT"])

        message_log.append(
            f"[INFO ] ConstraintAgent → Orchestrator | violations_before: {{hard: {hard}, soft: {soft}}}"
        )

        # ------------------------------------------------------------
        # 5. Optimiser step
        # ------------------------------------------------------------
        final_roster = self.optimizer_agent.add_topup_hours(
            roster=initial_roster,
            employees=employees,
            store=self.demand_agent.store_config,
            num_days=num_days,
        )

        message_log.append(
            f"[INFO ] OptimiserAgent → Orchestrator | roster_optimised: {len(final_roster.assignments)} assignments"
        )

        # ------------------------------------------------------------
        # 6. Safety check AFTER optimisation
        # ------------------------------------------------------------
        violations_after, summary = self.safety_agent.verify(
            roster=final_roster,
            employees=employees,
            store=self.demand_agent.store_config,
        )

        message_log.append(
            f"[WARN ] SafetyAgent → Orchestrator | safety_summary: {summary}"
        )

        # ------------------------------------------------------------
        # Return full pipeline output
        # ------------------------------------------------------------
        return (
            employees,
            initial_roster,
            final_roster,
            violations_before,
            violations_after,
            message_log,
        )
