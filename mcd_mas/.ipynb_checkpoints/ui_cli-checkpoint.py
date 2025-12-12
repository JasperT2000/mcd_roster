# mcd_mas/ui_cli.py

from typing import List, Dict
from .data_structures import minutes_to_hm, ShiftAssignment, Roster, Employee


def merge_continuous_shifts(assignments: List[ShiftAssignment]) -> List[ShiftAssignment]:
    """
    Same merging logic as exporter:
    - Merge consecutive shifts for same employee/day/station into one block.
    """
    if not assignments:
        return []

    sorted_assignments = sorted(
        assignments,
        key=lambda a: (a.employee_id, a.day_index, a.station, a.start_minute),
    )

    merged: List[ShiftAssignment] = []
    buffer: ShiftAssignment | None = None

    for a in sorted_assignments:
        if buffer is None:
            buffer = a
            continue

        if (
            a.employee_id == buffer.employee_id
            and a.day_index == buffer.day_index
            and a.station == buffer.station
            and a.start_minute == buffer.end_minute
        ):
            buffer = ShiftAssignment(
                employee_id=buffer.employee_id,
                day_index=buffer.day_index,
                station=buffer.station,
                start_minute=buffer.start_minute,
                end_minute=a.end_minute,
            )
        else:
            merged.append(buffer)
            buffer = a

    if buffer is not None:
        merged.append(buffer)

    return merged


class CLIView:
    """
    Simple but polished CLI "UI" for the rostering MAS.

    It:
      - shows a nice header
      - prints a system summary (employees, assignments)
      - shows violation summary
      - shows a compact day view using MERGED shifts
      - prints the agent message log at the end
    """

    # ----------------- Main sections -----------------

    def header(self) -> None:
        bar = "=" * 85
        print(f"\n{bar}")
        print(f"{'ROSTERING MULTI-AGENT SYSTEM'.center(85)}")
        print(f"{bar}\n")

    def summary(self, employees_count: int, initial_assignments: int, final_assignments: int) -> None:
        print("=== SYSTEM SUMMARY ===")
        print(f"Employees Loaded:       {employees_count}")
        print(f"Initial Assignments:    {initial_assignments}")
        print(f"Final Assignments:      {final_assignments}")
        print()

    def violations(self, violations) -> None:
        hard = [v for v in violations if v.severity == "HARD"]
        soft = [v for v in violations if v.severity == "SOFT"]

        print("=== VIOLATION SUMMARY ===")
        print(f"HARD Violations: {len(hard)}")
        print(f"SOFT Violations: {len(soft)}\n")

        if hard:
            print("Top HARD Violations:")
            for v in hard[:10]:
                print(f" - {v.employee_id}: {v.message}")
        print()

    # ----------------- Day-level views -----------------

    def day_summary(self, roster: Roster, day: int) -> None:
        """
        Show counts per station for a given day, using merged shifts.
        """
        print(f"=== DAY {day} SUMMARY ===")

        day_shifts = [a for a in roster.assignments if a.day_index == day]
        merged = merge_continuous_shifts(day_shifts)

        station_counts: Dict[str, int] = {}
        for a in merged:
            station_counts[a.station] = station_counts.get(a.station, 0) + 1

        print(f"Total Shifts: {len(merged)}")
        for st, ct in sorted(station_counts.items()):
            print(f"  {st:<10}: {ct}")
        print()

    def day_details(
        self,
        roster: Roster,
        employees: Dict[str, Employee],
        day: int,
    ) -> None:
        """
        Detailed per-shift view for a given day, using merged continuous shifts.
        """
        print(f"=== DAY {day} DETAIL VIEW ===")
        print(f"{'STATION':<11} {'EMPLOYEE':<20} SHIFT")
        print("-" * 50)

        day_shifts = [a for a in roster.assignments if a.day_index == day]
        merged = merge_continuous_shifts(day_shifts)

        merged_sorted = sorted(
            merged,
            key=lambda a: (a.station, a.start_minute, employees[a.employee_id].name),
        )

        for a in merged_sorted:
            emp = employees[a.employee_id]
            shift_str = f"{minutes_to_hm(a.start_minute)}–{minutes_to_hm(a.end_minute)}"
            print(f"{a.station:<11} {emp.name:<20} {shift_str}")

        print()

    # ----------------- Logs -----------------

    def show_logs(self, message_log: List[str]) -> None:
        """
        Pretty-print the orchestrator's message log.
        """
        print("=== AGENT MESSAGE LOG ===")
        for line in message_log:
            print(line)
        print("=== END MESSAGE LOG ===\n")
