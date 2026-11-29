import argparse
import csv
import json
import math
import time
from pathlib import Path

import airsim

parser = argparse.ArgumentParser()
parser.add_argument("plan", type=Path)
parser.add_argument("trace", type=Path)
args = parser.parse_args()
route = json.loads(args.plan.read_text(encoding="utf-8"))["Drone1"]
name = "Drone1"
client = airsim.MultirotorClient(ip="127.0.0.1", timeout_value=25)
if not client.ping() or client.listVehicles() != [name]:
    raise RuntimeError("Expected a local Blocks session containing only Drone1")
time.sleep(4)


def state():
    return client.getMultirotorState(vehicle_name=name)


def require(future):
    if future.get() is not True:
        raise RuntimeError("AirSim rejected or timed out on the motion command")


start = state().kinematics_estimated.position
clock = time.monotonic()
args.trace.parent.mkdir(parents=True, exist_ok=True)
with args.trace.open("w", newline="", encoding="utf-8") as stream:
    writer = csv.writer(stream)
    writer.writerow(("elapsed_s", "phase", "waypoint", "x_m", "y_m", "z_m", "speed_m_s", "landed_state", "collision"))

    def sample(phase, waypoint=""):
        current = state()
        position = current.kinematics_estimated.position
        speed = current.kinematics_estimated.linear_velocity.get_length()
        x, y, z = position.x_val - start.x_val, position.y_val - start.y_val, position.z_val - start.z_val
        collision = client.simGetCollisionInfo(vehicle_name=name).has_collided
        writer.writerow((round(time.monotonic() - clock, 3), phase, waypoint,
                         round(x, 4), round(y, 4), round(z, 4), round(speed, 4),
                         current.landed_state, collision))
        stream.flush()
        return x, y, z, speed, collision

    client.enableApiControl(True, vehicle_name=name)
    airborne = False
    try:
        if not client.armDisarm(True, vehicle_name=name):
            raise RuntimeError("Could not arm Drone1")
        sample("start")
        airborne = True
        require(client.moveByVelocityAsync(0, 0, -1.2, 2, vehicle_name=name))
        _, _, height, _, collision = sample("takeoff")
        if height > -0.5 or collision:
            raise RuntimeError("Takeoff telemetry outside acceptance limits")
        for number, point in enumerate(route, 1):
            deadline = time.monotonic() + 12
            while True:
                x, y, _, _, collision = sample("track", number)
                if collision:
                    raise RuntimeError(f"Collision while tracking waypoint {number}")
                dx, dy = point["x"] - x, point["y"] - y
                distance = math.hypot(dx, dy)
                if distance <= 0.23:
                    sample("reached", number)
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Waypoint {number} still {distance:.2f} m away")
                factor = min(1.3, 0.85 / distance)
                require(client.moveByVelocityZAsync(dx * factor, dy * factor, start.z_val + height,
                                                    0.35, vehicle_name=name))
        require(client.landAsync(timeout_sec=20, vehicle_name=name))
        deadline = time.monotonic() + 12
        while True:
            _, _, z, speed, _ = sample("landing")
            if abs(z) <= 0.15 and speed <= 0.1:
                airborne = False
                break
            if time.monotonic() >= deadline:
                raise TimeoutError("Landing telemetry outside acceptance limits")
            time.sleep(0.25)
    finally:
        try:
            if airborne:
                client.landAsync(timeout_sec=10, vehicle_name=name).get()
        finally:
            client.armDisarm(False, vehicle_name=name)
            client.enableApiControl(False, vehicle_name=name)
print(f"PASS: Drone1 reached {len(route)} waypoints and landing telemetry met tolerance")
