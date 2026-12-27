"""Repair blocked segments of a saved coverage route."""
import argparse
import heapq
import json
import math
from pathlib import Path


def shortest(start, end, allowed):
    def remaining(cell):
        return abs(end[0]-cell[0]) + abs(end[1]-cell[1])

    queue = [(remaining(start),0,start)]
    costs, parent = {start:0}, {}
    while queue:
        _, cost, cell = heapq.heappop(queue)
        if cost != costs[cell]:
            continue
        if cell == end:
            path = []
            while cell != start:
                path.append(cell)
                cell = parent[cell]
            return path[::-1]
        r,c = cell
        for neighbor in ((r+1,c),(r-1,c),(r,c+1),(r,c-1)):
            if neighbor in allowed and cost+1 < costs.get(neighbor,math.inf):
                parent[neighbor], costs[neighbor] = cell,cost+1
                heapq.heappush(queue,(cost+1+remaining(neighbor),cost+1,neighbor))
    raise ValueError(f"Obstacle disconnects route between {start} and {end}")


def repair(plan, obstacle):
    area = plan["area"]
    if not all(math.isfinite(obstacle[k]) for k in ("north_m","east_m","width_m","height_m","margin_m")):
        raise ValueError("Obstacle parameters must be finite")
    if min(obstacle["width_m"],obstacle["height_m"]) <= 0 or obstacle["margin_m"] < 0:
        raise ValueError("Invalid obstacle dimensions or margin")
    size = area["cell_m"]
    reach = obstacle["width_m"]/2 + obstacle["margin_m"] + size/2
    blocked = {(r,c) for r in range(area["rows"]) for c in range(area["columns"])
               if abs(area["north_min"]+(r+.5)*size-obstacle["north_m"]) <= reach
               and abs(area["east_min"]+(c+.5)*size-obstacle["east_m"]) <= reach}
    routes = {}
    for name, original in plan["routes"].items():
        before = list(map(tuple,original["cells"]))
        allowed = set(before)-blocked
        if before[0] not in allowed:
            raise ValueError(f"Blocked spawn for {name}")
        path, detours = [before[0]], []
        for target in before[1:]:
            if target in blocked or target == path[-1]:
                continue
            if sum(abs(a-b) for a,b in zip(path[-1],target)) == 1:
                path.append(target)
            else:
                segment = shortest(path[-1],target,allowed)
                detours.append([path[-1],*segment])
                path.extend(segment)
        if set(path) != allowed:
            raise ValueError(f"Incomplete repair for {name}")
        steps = [(b[0]-a[0],b[1]-a[1]) for a,b in zip(path,path[1:])]
        routes[name] = dict(axis=original["axis"],cells=path,detours=detours,length_m=len(steps)*size,
                            turns=sum(a!=b for a,b in zip(steps,steps[1:])))
    return dict(area=area,mode=plan["mode"],obstacle=obstacle,blocked=sorted(blocked),routes=routes)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ("baseline","obstacle","output"):
        cli.add_argument(arg,type=Path)
    args = cli.parse_args()
    result = repair(json.loads(args.baseline.read_text()),json.loads(args.obstacle.read_text()))
    args.output.mkdir(parents=True,exist_ok=True)
    (args.output/"routes.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
