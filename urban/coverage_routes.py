"""Build and compare row-wise and column-wise coverage routes for assigned bands."""
import argparse
from collections import deque
from functools import lru_cache
import json
import math
from pathlib import Path


def bridge(start, end, allowed):
    if abs(start[0]-end[0]) + abs(start[1]-end[1]) == 1:
        return [end]
    parent = {start: None}
    queue = deque([start])
    while queue and end not in parent:
        r, c = queue.popleft()
        for cell in ((r+1,c), (r,c+1), (r-1,c), (r,c-1)):
            if cell in allowed and cell not in parent:
                parent[cell] = (r,c)
                queue.append(cell)
    if end not in parent:
        raise ValueError(f"Disconnected partition between {start} and {end}")
    path = []
    while end != start:
        path.append(end)
        end = parent[end]
    return path[::-1]


def sweep(cells, axis, reverse_lines, reverse_first):
    lines = {}
    for cell in cells:
        lines.setdefault(cell[axis], []).append(cell)
    path = [min(cells)]  # Matches the partition spawn.
    for i, line in enumerate(sorted(lines, reverse=reverse_lines)):
        for goal in sorted(lines[line], reverse=bool(i % 2) ^ reverse_first):
            path.extend(bridge(path[-1], goal, cells))
    steps = [(b[0]-a[0], b[1]-a[1]) for a,b in zip(path,path[1:])]
    turns = sum(a != b for a,b in zip(steps,steps[1:]))
    return len(steps), turns, path


def plan(layout, mode):
    area = layout["area"]
    routes = {}
    for band in layout[mode]:
        cells = set(map(tuple, band["cells"]))
        if not cells:
            raise ValueError(f"Empty partition for {band['name']}")
        options = {}
        for axis, label in enumerate(("rows","columns")):
            steps, turns, path = min(sweep(cells, axis, a, b) for a in (False,True) for b in (False,True))
            options[label] = dict(length_m=steps*area["cell_m"], turns=turns, cells=path)
        axis = min(options, key=lambda k: (options[k]["length_m"],options[k]["turns"]))
        route = options[axis]
        if set(route["cells"]) != cells:
            raise ValueError("Incomplete coverage")
        routes[band["name"]] = dict(axis=axis, **route, alternatives={
            k: {"length_m": v["length_m"], "turns": v["turns"]} for k,v in options.items()})
    return dict(area=area, mode=mode, routes=routes)


def plan_speed_balanced(layout, speeds_mps):
    """Find the connected column bands with the lowest predicted fleet finish time."""
    area = layout["area"]
    bands = layout["balanced"]
    names = [band["name"] for band in bands]
    if set(speeds_mps) != set(names) or any(
        type(speed) not in (int, float) or not math.isfinite(speed) or speed <= 0
        for speed in speeds_mps.values()
    ):
        raise ValueError("Provide a positive finite speed in m/s for every drone")
    columns = area["columns"]
    cells_by_column = [[] for _ in range(columns)]
    for band in bands:
        for row, column in band["cells"]:
            cells_by_column[column].append((row, column))

    @lru_cache(None)
    def candidate(left, right):
        cells = [cell for column in cells_by_column[left:right] for cell in column]
        if not cells:
            return None
        try:
            # The existing planner rejects any band it cannot cover from its spawn.
            route = plan(dict(area=area, candidate=[dict(name="band", cells=cells)]),
                         "candidate")["routes"]["band"]
        except ValueError:
            return None
        first_visits = {cell: step for step, cell in reversed(list(enumerate(route["cells"])))}
        return route, max(first_visits.values()) * area["cell_m"]

    states = {0: (0.0, (0,))}
    for index, name in enumerate(names, 1):
        next_states = {}
        endpoints = range(index, columns - (len(names)-index) + 1)
        if index == len(names):
            endpoints = (columns,)
        for right in endpoints:
            choices = []
            for left, (prior_finish, cuts) in states.items():
                if left >= right:
                    continue
                option = candidate(left, right)
                if option is not None:
                    _, coverage_distance = option
                    finish = coverage_distance / speeds_mps[name]
                    choices.append((max(prior_finish, finish), cuts + (right,)))
            if choices:
                next_states[right] = min(choices)
        states = next_states
    if columns not in states:
        raise ValueError("No connected column-band partition for this fleet")
    _, cuts = states[columns]
    routes = {}
    predicted = {}
    for name, left, right in zip(names, cuts, cuts[1:]):
        routes[name], coverage_distance = candidate(left, right)
        predicted[name] = coverage_distance / speeds_mps[name]
    return dict(area=area, mode="speed_balanced", routes=routes, column_boundaries=cuts,
                predicted_seconds=predicted)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("layout", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--mode", choices=("balanced","equal_width","speed_balanced"), default="balanced")
    cli.add_argument("--speeds", type=json.loads, help="JSON object mapping drone names to speeds in m/s")
    args = cli.parse_args()
    layout = json.loads(args.layout.read_text(encoding="utf-8"))
    if args.mode == "speed_balanced":
        if not isinstance(args.speeds, dict):
            cli.error("speed_balanced requires --speeds as a JSON object")
        result = plan_speed_balanced(layout, args.speeds)
    else:
        result = plan(layout, args.mode)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output/"routes.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
