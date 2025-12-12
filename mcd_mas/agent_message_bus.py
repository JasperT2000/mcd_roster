# mcd_mas/agent_message_bus.py

from __future__ import annotations
from dataclasses import dataclass
from typing import Any, List


@dataclass
class AgentMessage:
    """
    Simple message object passed between agents.
    """
    sender: str
    receiver: str
    type: str          # e.g. "summary", "violations", "demand_notice"
    payload: Any       # free-form data (dict, list, str, etc.)
    level: str = "INFO"  # INFO / WARN / ERROR


class MessageBus:
    """
    Very lightweight in-memory message bus.
    Agents push messages, Orchestrator reads them for logs/UX.
    """

    def __init__(self) -> None:
        self._messages: List[AgentMessage] = []

    def send(self, message: AgentMessage) -> None:
        self._messages.append(message)

    @property
    def messages(self) -> List[AgentMessage]:
        return list(self._messages)

    def pretty_print(self) -> None:
        """
        Helper for CLI demo – prints all messages in order.
        """
        print("\n=== AGENT MESSAGE LOG ===")
        for m in self._messages:
            tag = f"{m.level.upper():<5}"
            print(f"[{tag}] {m.sender} → {m.receiver} | {m.type}: {m.payload}")
        print("=== END MESSAGE LOG ===\n")
