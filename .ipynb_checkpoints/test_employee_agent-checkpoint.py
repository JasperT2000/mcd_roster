# test_employee_agent.py
# Keep this in project root: /Users/jasper/Desktop/mcd

from mcd_mas.agent_employee import EmployeeAgent
from mcd_mas.data_structures import minutes_to_hm


def main():
    agent = EmployeeAgent("employee_availability_2weeks.xlsx")
    employees = agent.load_employees()

    print(f"\nLoaded {len(employees)} employees\n")

    # Show first 3 employees
    for i, emp in enumerate(employees.values()):
        if i >= 3:
            break

        print("=" * 80)
        print(f"ID       : {emp.id}")
        print(f"Name     : {emp.name}")
        print(f"Contract : {emp.contract_type}")
        print(f"Skills   : {emp.skills}")

        # Build a dict for easy access: day → list of windows
        day_windows = {d: [] for d in range(14)}
        for aw in emp.availability:
            day_windows[aw.day_index].append((aw.start_minute, aw.end_minute))

        for day in range(14):
            windows = day_windows[day]
            if not windows:
                print(f"  Day {day}: OFF")
            else:
                pretty = ", ".join(
                    f"{minutes_to_hm(s)}-{minutes_to_hm(e)}" for s, e in windows
                )
                print(f"  Day {day}: {pretty}")

        print()

if __name__ == "__main__":
    main()
