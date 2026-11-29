"""Validate the output of one Blocks swarm mission."""
import argparse
import csv
import itertools
import json
import math
import random
from pathlib import Path


def rows(directory, name):
    with (directory / name).open(newline="", encoding="utf-8") as source:
        return list(csv.DictReader(source))


def verify(directory):
    root = Path(__file__).resolve().parent
    summary = json.loads((directory / "summary.json").read_text())
    plan = json.loads((directory / "plan.json").read_text())
    config = json.loads((root / "mission.json").read_text(encoding="utf-8-sig"))
    search = json.loads((root / "search.json").read_text(encoding="utf-8-sig"))
    events = rows(directory, "events.csv")
    messages = rows(directory, "messages.csv")
    trace = [row for row in rows(directory, "trajectory.csv") if row["phase"] == "search"]
    assert summary["error"] is None and not summary["airborne_collision_flags"]
    assert all(row["collision"] == "False" for row in trace)
    for phase in ("takeoff", "landing"):
        actual = [(row["kind"], row["vehicle"]) for row in events if row["kind"].startswith(phase)]
        assert actual == [(f"{phase}_{edge}", name) for name in plan for edge in ("start", "end")]
    assert set(summary["landed"]) == set(plan)
    by_tick = {}
    for row in trace:
        by_tick.setdefault(row["tick"], {})[row["name"]] = tuple(
            float(row[key]) for key in ("x_m", "y_m", "z_m")
        )
    assert all(set(positions) == set(plan) for positions in by_tick.values())
    measured = min(math.dist(a, b) for positions in by_tick.values()
                   for a, b in itertools.combinations(positions.values(), 2))
    assert math.isclose(measured, summary["minimum_distance_m"], abs_tol=1e-9)
    profile = summary["profile"]
    if profile == "pause":
        assert any(row["kind"] == "pause" and " m" in row["detail"] for row in events)
        assert any(row["kind"] == "pause_probe_pass" for row in events)
        assert not any(row["kind"] == "search_complete" for row in events)
    else:
        assert summary["waypoints"] == {name: len(route) for name, route in plan.items()}
        bounds = {name: (min(p["column"] for p in route), 1 + max(p["column"] for p in route))
                  for name, route in plan.items()}
        expected = set()
        expected_targets = set()
        for row in trace:
            x, y = float(row["x_m"]), float(row["y_m"])
            r = math.floor((x - search["north_min"]) / search["cell_m"])
            c = math.floor((y - search["east_min"]) / search["cell_m"])
            left, right = bounds[row["name"]]
            assert 0 <= r < search["rows"] and left <= c < right
            expected.add((r, c))
            expected_targets.update(target["id"] for target in config["targets"]
                                    if math.hypot(x-target["x"], y-target["y"]) <= config["detection_radius_m"])
        grid = {(int(row["row"]), int(row["column"])) for row in rows(directory, "coverage.csv") if row["covered"] == "1"}
        coverage_events = [tuple(map(int, row["detail"].split(","))) for row in events if row["kind"] == "cell_covered"]
        assert len(coverage_events) == len(expected) == search["rows"] * search["columns"]
        assert set(coverage_events) == grid == expected
        discoveries = [row["detail"] for row in events if row["kind"] == "target_found"]
        assert len(discoveries) == len(expected_targets) == len(config["targets"])
        assert set(discoveries) == expected_targets
        assert summary["minimum_distance_m"] >= config["minimum_distance_m"]
    rng = random.Random(config["seed"])
    send_rows = [row for row in messages if row["status"] in {"queued", "dropped"}]
    receipts = {row["sequence"]: row for row in messages if row["status"] in {"delivered", "stale"}}
    assert len(receipts) == sum(row["status"] == "queued" for row in send_rows)
    for sequence, row in enumerate(send_rows, 1):
        assert int(row["sequence"]) == sequence
        lossy = profile == "lossy"
        drop = rng.random() < (config["packet_loss"] if lossy else 0)
        if drop:
            assert row["status"] == "dropped" and row["sequence"] not in receipts
        else:
            expected_delay = rng.randint(*(config["delay_ticks"] if lossy else [0, 0]))
            assert row["status"] == "queued" and row["sequence"] in receipts
            assert int(receipts[row["sequence"]]["tick"]) - int(row["sent_tick"]) == expected_delay
    last_by_link = {}
    for row in messages:
        if row["status"] not in {"delivered", "stale"}:
            continue
        link = row["sender"], row["receiver"]
        seq = int(row["sequence"])
        last = last_by_link.get(link, 0)
        assert row["status"] == ("stale" if seq <= last else "delivered")
        last_by_link[link] = max(last, seq)
    if profile == "lossy":
        assert any(row["status"] == "dropped" for row in send_rows)
        assert any(int(row["due_tick"]) > int(row["sent_tick"]) for row in receipts.values())
    return profile, len(trace), len(send_rows), len(receipts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, nargs="+")
    for path in parser.parse_args().output:
        profile, samples, sent, received = verify(path)
        print(f"PASS {profile}: {samples} position samples, {sent} messages, {received} arrivals")

