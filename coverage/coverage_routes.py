"""Build and compare row-wise and column-wise coverage routes for assigned bands."""
import argparse
from collections import deque
import json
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


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("layout", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--mode", choices=("balanced","equal_width"), default="balanced")
    args = cli.parse_args()
    result = plan(json.loads(args.layout.read_text(encoding="utf-8")), args.mode)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output/"routes.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
