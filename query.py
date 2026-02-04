import os
from dotenv import load_dotenv

from repair_db_skill import init_db, get_vehicle_timeline, get_vehicle_summary

def main():
    load_dotenv()
    engine = init_db(os.environ["DATABASE_URL"])

    # ✅ 用你写入时的 VIN 或 plate（优先 VIN）
    vin = "LDC613P23A1234567"
    # plate = "粤B·A23X9"

    # 1) 时间轴
    timeline = get_vehicle_timeline(vin=vin, limit=20, engine=engine)
    print("\n=== TIMELINE ===")
    for e in timeline:
        print(
            f"- event_id={e['event_id']}  "
            f"time={e['event_time']}  "
            f"odo={e['odometer_km']}  "
            f"cost_cents={e['total_cost_cents']}  "
            f"items={e['work_items']}"
        )

    # 2) 汇总
    summary = get_vehicle_summary(vin=vin, days=180, engine=engine)
    print("\n=== SUMMARY ===")
    print(summary)

if __name__ == "__main__":
    main()
