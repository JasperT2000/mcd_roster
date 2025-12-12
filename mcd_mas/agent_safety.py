# mcd_mas/agent_safety.py

from dataclasses import dataclass, field
from typing import List, Dict

from .data_structures import Roster
from .agent_constraints import ConstraintAgent


@dataclass
class SafetyAgent:
    """
    Performs a final safety verification on the roster after optimisation.
    - Re-runs constraints
    - Summarises remaining violations
    - Returns (violations, summary)

    This version works with a zero-argument constructor.
    """

    constraint_agent: ConstraintAgent = field(default_factory=ConstraintAgent)

    def verify(self, roster: Roster, employees, store):
        violations = self.constraint_agent.validate(roster, employees, store)

        summary = {
            "total": len(violations),
            "hard": sum(1 for v in violations if v.severity == "HARD"),
            "soft": sum(1 for v in violations if v.severity == "SOFT"),
        }

        return violations, summary
