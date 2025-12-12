# mcd_mas/exporter.py

import csv
from typing import List, Dict
from .data_structures import minutes_to_hm, ShiftAssignment, Roster, Employee


def merge_continuous_shifts(assignments: List[ShiftAssignment]) -> List[ShiftAssignment]:
    """
    Merge consecutive segment shifts for the same employee, same day, same station.

    Example:
        06:30–11:00 + 11:00–14:00  ->  06:30–14:00

    This is purely a post-processing step for readability (CSV + CLI),
    it does NOT change the internal scheduler logic.
    """
    if not assignments:
        return []

    # Sort: employee, day, station, start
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

        # Mergeable if exactly touching and same emp/day/station
        if (
            a.employee_id == buffer.employee_id
            and a.day_index == buffer.day_index
            and a.station == buffer.station
            and a.start_minute == buffer.end_minute
        ):
            # Extend the current buffer's end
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


def export_clean_schedule(
    roster: Roster,
    employees: Dict[str, Employee],
    filename: str = "clean_schedule.csv",
) -> List[ShiftAssignment]:
    """
    Export a CLEAN, ANALYST-FRIENDLY CSV.

    Each row = one continuous shift block:
        day, station, employee_id, employee_name, shift, hours

    - All segment fragments are merged.
    - Sorted by day → station → start time.
    """

    # 1) Merge continuous blocks so the same person doesn't appear twice
    merged_assignments = merge_continuous_shifts(roster.assignments)

    # 2) Sort for nice reading in Excel
    merged_assignments = sorted(
        merged_assignments,
        key=lambda a: (a.day_index, a.station, a.start_minute),
    )

    rows: List[list] = []

    for a in merged_assignments:
        emp = employees[a.employee_id]
        shift_str = f"{minutes_to_hm(a.start_minute)}–{minutes_to_hm(a.end_minute)}"
        hours = round((a.end_minute - a.start_minute) / 60.0, 2)

        rows.append(
            [
                a.day_index,        # 0–13
                a.station,          # KITCHEN / COUNTER / MCCAFE / DESSERT / ...
                a.employee_id,      # 1001, 1002, ...
                emp.name,           # James Smith
                shift_str,          # 06:30–14:00
                hours,              # 7.5
            ]
        )

    header = ["day", "station", "employee_id", "employee_name", "shift", "hours"]

    with open(filename, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)

    print(f"[EXPORT] Clean schedule written to {filename} ({len(rows)} rows)")

    # Return merged list in case CLI or other layers want to reuse it
    return merged_assignments
