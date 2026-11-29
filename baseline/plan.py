import argparse
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def build_plan(config):
    rows, columns, vehicles = (config[key] for key in ("rows", "columns", "vehicles"))
    cell = config["cell_m"]
    if any(type(value) is not int or value < 1 for value in (rows, columns, vehicles)):
        raise ValueError("rows, columns and vehicles must be positive integers")
    if not math.isfinite(cell) or cell <= 0 or columns % vehicles:
        raise ValueError("cell_m must be positive and columns must divide evenly among vehicles")
    north, east = config["north_min"], config["east_min"]
    if not all(math.isfinite(value) for value in (north, east)):
        raise ValueError("origin must be finite")
    width = columns // vehicles
    plan = {}
    for index in range(vehicles):
        route = []
        for lane in range(width):
            column = index * width + lane
            order = range(rows) if lane % 2 == 0 else range(rows - 1, -1, -1)
            route.extend(
                {"row": row, "column": column,
                 "x": north + (row + 0.5) * cell, "y": east + (column + 0.5) * cell}
                for row in order
            )
        plan[f"Drone{index + 1}"] = route
    expected = {(row, column) for row in range(rows) for column in range(columns)}
    visited = [(point["row"], point["column"]) for route in plan.values() for point in route]
    if set(visited) != expected or len(visited) != len(expected):
        raise RuntimeError("Plan must assign every cell exactly once")
    return plan


def write_map(path, config, plan):
    scale = 65
    left, top = 85, 60
    rows, columns = config["rows"], config["columns"]
    width, height = columns * scale, rows * scale
    palette = ("#15748c", "#bd581c", "#6651a3")
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width+140}" height="{height+130}">',
           '<rect width="100%" height="100%" fill="white"/>',
           '<g font-family="sans-serif" font-size="14" fill="#17232b">',
           '<text x="22" y="29" font-size="20">Equal strips · planned search routes</text>']
    for index, (name, route) in enumerate(plan.items()):
        color = palette[index % len(palette)]
        for point in route:
            x, y = left + point["column"] * scale, top + point["row"] * scale
            svg.append(f'<rect x="{x}" y="{y}" width="{scale}" height="{scale}" fill="{color}" fill-opacity=".12" stroke="#c5cdd2"/>')
        centers = [(left + (p["column"] + .5) * scale, top + (p["row"] + .5) * scale) for p in route]
        coordinates = " ".join(f"{x},{y}" for x, y in centers)
        svg.append(f'<polyline points="{coordinates}" fill="none" stroke="{color}" stroke-width="3"/>')
        for order, (x, y) in enumerate(centers, 1):
            svg.append(f'<circle cx="{x}" cy="{y}" r="11" fill="{color}"/>')
            svg.append(f'<text x="{x}" y="{y+4}" text-anchor="middle" fill="white" font-size="10">{order}</text>')
        x = left + (route[0]["column"] + .5) * scale
        svg.append(f'<text x="{x}" y="{top-8}" fill="{color}">{name}</text>')
    svg.extend([f'<text x="{left}" y="{top+height+28}">Easting (Y) →</text>',
                f'<text x="12" y="{top+height/2}">X ↓</text>',
                f'<text x="{left}" y="{top+height+50}">Cell size: {config["cell_m"]:g} m</text>', '</g></svg>'])
    path.write_text("\n".join(svg), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=ROOT / "search.json")
    parser.add_argument("--output", type=Path, default=ROOT / "output")
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8-sig"))
    plan = build_plan(config)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "plan.json").write_text(json.dumps(plan, indent=2), encoding="utf-8")
    write_map(args.output / "plan.svg", config, plan)
    print(f"PASS: {sum(map(len, plan.values()))} unique cells across {len(plan)} strips")
