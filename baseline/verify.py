"""Verify a recorded first-stage run against its offline plan."""
import argparse
import csv
import json
import math
from pathlib import Path


def verify(output):
    plan = json.loads((output / "plan.json").read_text(encoding="utf-8"))
    with (output / "trace.csv").open(newline="", encoding="utf-8") as stream:
        trace = list(csv.DictReader(stream))
    if not trace or trace[0]["phase"] != "start" or trace[-1]["phase"] != "landing":
        raise ValueError("Trace must include both the start and final landing")
    elapsed = [float(row["elapsed_s"]) for row in trace]
    if elapsed != sorted(elapsed):
        raise ValueError("Trace timestamps must be nondecreasing")
    route = plan["Drone1"]
    reached = [row for row in trace if row["phase"] == "reached"]
    if [int(row["waypoint"]) for row in reached] != list(range(1, len(route) + 1)):
        raise ValueError("Recorded waypoint sequence differs from the plan")
    errors = [math.hypot(float(row["x_m"]) - point["x"], float(row["y_m"]) - point["y"])
              for row, point in zip(reached, route, strict=True)]
    # The trace stores coordinates rounded to four decimal places.
    if max(errors) > 0.2301:
        raise ValueError("Recorded waypoint error exceeds tolerance")
    airborne = [row for row in trace if row["phase"] in {"takeoff", "track", "reached"}]
    if any(row["collision"] != "False" for row in airborne):
        raise ValueError("Collision flag during the airborne route")
    if not any(row["phase"] == "takeoff" and float(row["z_m"]) < -0.5 for row in airborne):
        raise ValueError("Trace does not demonstrate takeoff")
    landing = trace[-1]
    if abs(float(landing["z_m"])) > 0.15 or float(landing["speed_m_s"]) > 0.1:
        raise ValueError("Final landing telemetry is outside tolerance")
    return {
        "waypoints_reached": len(reached),
        "max_horizontal_error_m": round(max(errors), 4),
        "airborne_collision_samples": 0,
        "ground_contact_flag_samples": sum(row["collision"] == "True" for row in trace),
        "elapsed_s": elapsed[-1],
        "landing_z_m": float(landing["z_m"]),
        "landing_speed_m_s": float(landing["speed_m_s"]),
        "landing_raw_state": int(landing["landed_state"]),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.output), indent=2))
