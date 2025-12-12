from mcd_mas.agent_store_demand import StoreDemandAgent
from mcd_mas.data_structures import hm_to_minutes


# Define your segments manually
segments = [
    ("Morning", hm_to_minutes("06:30"), hm_to_minutes("11:00")),
    ("Lunch", hm_to_minutes("11:00"), hm_to_minutes("14:00")),
    ("Afternoon", hm_to_minutes("14:00"), hm_to_minutes("17:00")),
    ("Dinner", hm_to_minutes("17:00"), hm_to_minutes("23:00")),
]


def main():
    agent = StoreDemandAgent(
        csv_path="store_structure_staff_estimate.csv",
        store_id="Store_1",
        store_type="CBD"      # or "SUBURBAN"
    )

    demand = agent.generate_2week_demand(segments)

    print("\n=== Day 0 Demand ===")
    for seg, info in demand[0].items():
        print(seg, info)

    print("\n=== Day 7 Demand ===")
    for seg, info in demand[7].items():
        print(seg, info)


if __name__ == "__main__":
    main()
