import argparse
import csv
import heapq
import itertools
import json
import math
import random
import time
from pathlib import Path

import airsim


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


class Executor:
    def __init__(self, name, route, spawn, search):
        self.name = name
        self.route = route
        self.index = 0
        self.spawn = (spawn["X"], spawn["Y"], spawn["Z"])
        self.origin = None
        self.altitude = None
        self.initial_collision_stamp = None
        cell = search["cell_m"]
        east = search["east_min"]
        self.bounds = (
            search["north_min"], search["north_min"] + search["rows"] * cell,
            east + min(p["column"] for p in route) * cell,
            east + (max(p["column"] for p in route) + 1) * cell,
        )

    def position(self, state):
        p = state.kinematics_estimated.position
        return tuple(value - offset + spawn for value, offset, spawn
                     in zip((p.x_val, p.y_val, p.z_val), self.origin, self.spawn))

    def velocity(self, position, period):
        x, y, _ = position
        xmin, xmax, ymin, ymax = self.bounds
        if not (xmin <= x < xmax and ymin <= y < ymax):
            raise ValueError(f"{self.name} outside assigned strip")
        while self.index < len(self.route):
            p = self.route[self.index]
            dx, dy = p["x"] - x, p["y"] - y
            distance = math.hypot(dx, dy)
            if distance > 0.23:
                scale = min(1.3, 0.8 / distance)
                vx, vy = dx * scale, dy * scale
                if not (xmin <= x + vx * period < xmax
                        and ymin <= y + vy * period < ymax):
                    raise ValueError(f"{self.name} outside assigned strip or predicted boundary")
                return vx, vy
            self.index += 1
        return 0, 0


class Network:
    def __init__(self, config, writer):
        self.rng = random.Random(config["seed"])
        self.loss = config["packet_loss"]
        self.delay = config["delay_ticks"]
        self.write = writer
        self.pending = []
        self.sequence = 0
        self.latest = {}

    def send(self, tick, sender, receiver, waypoint):
        self.sequence += 1
        packet = (self.sequence, sender, receiver, waypoint, tick)
        if self.rng.random() < self.loss:
            self.write.writerow((tick, *packet, "dropped", ""))
            return
        due = tick + self.rng.randint(*self.delay)
        heapq.heappush(self.pending, (due, packet))
        self.write.writerow((tick, *packet, "queued", due))

    def deliver(self, tick):
        while self.pending and self.pending[0][0] <= tick:
            due, packet = heapq.heappop(self.pending)
            seq, sender, receiver, _, _ = packet
            key = sender, receiver
            status = "stale" if seq <= self.latest.get(key, 0) else "delivered"
            if status == "delivered":
                self.latest[key] = seq
            self.write.writerow((tick, *packet, status, due))


def require(future):
    if future.get() is not True:
        raise RuntimeError("AirSim motion command failed")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--profile", choices=("normal", "lossy", "pause"), default="normal")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    search = read(root / "search.json")
    config = read(root / "mission.json")
    if args.profile == "normal":
        config.update(packet_loss=0, delay_ticks=[0, 0])
    if args.profile == "pause":
        config["minimum_distance_m"] = 2.2
    period = config["period_s"]
    plan = read(args.output / "plan.json")
    settings = read(root / "settings-search.json")["Vehicles"]
    executors = [Executor(name, route, settings[name], search) for name, route in plan.items()]
    names = [executor.name for executor in executors]
    client = airsim.MultirotorClient(ip="127.0.0.1", timeout_value=25)
    if not client.ping() or sorted(client.listVehicles()) != sorted(names):
        raise RuntimeError("Expected the three configured Blocks vehicles")
    time.sleep(4)
    clock = time.monotonic()
    covered, found = set(), set()
    armed = []
    landed = {}
    first_collisions = set()
    paused = False
    minimum = float("inf")
    error = None
    with (args.output / "trajectory.csv").open("w", newline="", encoding="utf-8") as tf, (
        args.output / "events.csv").open("w", newline="", encoding="utf-8") as ef, (
        args.output / "messages.csv").open("w", newline="", encoding="utf-8") as mf:
        trace, events, messages = (csv.writer(f) for f in (tf, ef, mf))
        trace.writerow(("seconds", "tick", "phase", "name", "x_m", "y_m", "z_m", "waypoints", "collision"))
        events.writerow(("seconds", "tick", "kind", "vehicle", "detail"))
        messages.writerow(("tick", "sequence", "sender", "receiver", "waypoints", "sent_tick", "status", "due_tick"))
        network = Network(config, messages)

        def event(tick, kind, name="", detail=""):
            events.writerow((round(time.monotonic() - clock, 3), tick, kind, name, detail))
            ef.flush()

        def state(name):
            return client.getMultirotorState(vehicle_name=name)

        def velocity(executor, vx, vy, duration=period):
            return client.moveByVelocityZAsync(vx, vy, executor.altitude, duration, vehicle_name=executor.name)

        tick = 0
        try:
            for executor in executors:
                name = executor.name
                p = state(name).kinematics_estimated.position
                executor.origin = p.x_val, p.y_val, p.z_val
                event(tick, "route_assigned", name, len(executor.route))
                client.enableApiControl(True, vehicle_name=name)
                armed.append(executor)
                if not client.armDisarm(True, vehicle_name=name):
                    raise RuntimeError(f"Could not arm {name}")
                event(tick, "takeoff_start", name)
                require(client.moveByVelocityAsync(0, 0, -1.2, 2, vehicle_name=name))
                executor.altitude = state(name).kinematics_estimated.position.z_val
                if executor.altitude > executor.origin[2] - 0.5:
                    raise RuntimeError(f"Takeoff height not reached by {name}")
                executor.initial_collision_stamp = client.simGetCollisionInfo(vehicle_name=name).time_stamp
                velocity(executor, 0, 0, 12)
                event(tick, "takeoff_end", name)

            for tick in range(1, 230):
                positions = {}
                commands = []
                for executor in executors:
                    name = executor.name
                    position = executor.position(state(name))
                    positions[name] = position
                    x, y, z = position
                    contact = client.simGetCollisionInfo(vehicle_name=name)
                    collision = contact.has_collided and contact.time_stamp != executor.initial_collision_stamp
                    if z > executor.spawn[2] - 0.5:
                        raise RuntimeError(f"{name} lost airborne height during search: {z:.3f} m")
                    trace.writerow((round(time.monotonic() - clock, 3), tick, "search", name,
                                    x, y, z, executor.index, collision))
                    if collision and name not in first_collisions:
                        first_collisions.add(name)
                        event(tick, "airborne_collision_flag", name)
                    if collision:
                        raise RuntimeError(f"Airborne collision flag for {name}")
                    row = math.floor((x - search["north_min"]) / search["cell_m"])
                    col = math.floor((y - search["east_min"]) / search["cell_m"])
                    if 0 <= row < search["rows"] and 0 <= col < search["columns"] and (row, col) not in covered:
                        covered.add((row, col))
                        event(tick, "cell_covered", name, f"{row},{col}")
                    for target in config["targets"]:
                        if target["id"] not in found and math.hypot(x-target["x"], y-target["y"]) <= config["detection_radius_m"]:
                            found.add(target["id"])
                            event(tick, "target_found", name, target["id"])
                distances = [(math.dist(positions[a], positions[b]), a, b)
                             for a, b in itertools.combinations(names, 2)]
                distance, first, second = min(distances)
                minimum = min(minimum, distance)
                reason = ""
                if distance < config["minimum_distance_m"]:
                    reason = f"{first}/{second}: {distance:.3f} m"
                else:
                    try:
                        commands = [executor.velocity(positions[executor.name], period) for executor in executors]
                    except ValueError as exc:
                        reason = str(exc)
                if reason:
                    if not paused:
                        event(tick, "pause", detail=reason)
                        paused = True
                    commands = [(0, 0)] * len(executors)
                    if args.profile == "pause":
                        for future in [velocity(executor, 0, 0) for executor in executors]:
                            require(future)
                        event(tick, "pause_probe_pass", detail="hold acknowledged")
                        break
                elif paused:
                    event(tick, "resume")
                    paused = False
                if tick % 4 == 1:
                    for executor in executors:
                        for receiver in names:
                            if receiver != executor.name:
                                network.send(tick, executor.name, receiver, executor.index)
                network.deliver(tick)
                if not paused and all(executor.index == len(executor.route) for executor in executors):
                    event(tick, "search_complete")
                    break
                for future in [velocity(executor, *command) for executor, command in zip(executors, commands)]:
                    require(future)
            else:
                raise TimeoutError("Mission tick budget exhausted")
        except Exception as exc:
            error = str(exc)
            event(tick, "mission_error", detail=error)
        finally:
            for delivery_tick in range(tick + 1, tick + max(config["delay_ticks"]) + 1):
                network.deliver(delivery_tick)
            for executor in armed:
                if executor.altitude is not None:
                    velocity(executor, 0, 0, 80)
            for executor in armed:
                name = executor.name
                event(tick, "landing_start", name)
                try:
                    require(client.landAsync(timeout_sec=20, vehicle_name=name))
                    deadline = time.monotonic() + 10
                    while True:
                        current = state(name)
                        x, y, z = executor.position(current)
                        speed = current.kinematics_estimated.linear_velocity.get_length()
                        if abs(z - executor.spawn[2]) <= .15 and speed <= .1:
                            landed[name] = {"z_m": z, "speed_m_s": speed, "raw_state": current.landed_state}
                            trace.writerow((round(time.monotonic()-clock, 3), tick, "landing", name,
                                            x, y, z, executor.index, client.simGetCollisionInfo(vehicle_name=name).has_collided))
                            event(tick, "landing_end", name, current.landed_state)
                            break
                        if time.monotonic() >= deadline:
                            raise TimeoutError("Landing telemetry did not settle")
                        time.sleep(.25)
                except Exception as exc:
                    error = error or str(exc)
                    event(tick, "landing_error", name, str(exc))
                finally:
                    client.armDisarm(False, vehicle_name=name)
                    client.enableApiControl(False, vehicle_name=name)

    summary = {
        "profile": args.profile, "network_seed": config["seed"],
        "waypoints": {e.name: e.index for e in executors},
        "covered_cells": len(covered), "total_cells": search["rows"] * search["columns"],
        "targets_found": sorted(found), "minimum_distance_m": minimum if math.isfinite(minimum) else None,
        "airborne_collision_flags": sorted(first_collisions), "landed": landed, "error": error,
    }
    with (args.output / "coverage.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(("row", "column", "covered"))
        writer.writerows((r, c, int((r, c) in covered)) for r in range(search["rows"]) for c in range(search["columns"]))
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary))
    if error or len(landed) != len(names) or (
        args.profile == "pause" and not paused
    ) or (
        args.profile != "pause" and (
            any(e.index != len(e.route) for e in executors)
            or len(covered) != summary["total_cells"] or len(found) != len(config["targets"])
        )
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()


