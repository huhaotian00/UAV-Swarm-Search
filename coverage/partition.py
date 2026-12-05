"""Divide an NED grid into contiguous column bands."""
import argparse
import json
import math
from pathlib import Path

COLORS = ("#096f91", "#ad4d16", "#6543a1", "#1e7554")


def split(config):
    rows, columns, fleet = (config[key] for key in ("rows", "columns", "vehicles"))
    if any(type(n) is not int or n < 1 for n in (rows, columns, fleet)) or not fleet <= columns <= 128 or rows > 128:
        raise ValueError("Require a grid up to 128 by 128 and at least one column per drone")
    for key in ("north_min", "east_min", "cell_m"):
        value = config[key]
        if type(value) not in (float, int) or not math.isfinite(value) or (key == "cell_m" and value <= 0):
            raise ValueError(f"Invalid {key}")
    excluded = set()
    for rectangle in config.get("excluded_rectangles", []):
        if type(rectangle) is not list or len(rectangle) != 4 or any(type(n) is not int for n in rectangle):
            raise ValueError("Each exclusion needs four integer indices")
        r0, r1, c0, c1 = rectangle
        if not (0 <= r0 < r1 <= rows and 0 <= c0 < c1 <= columns):
            raise ValueError("Exclusion outside the grid")
        excluded.update((r, c) for r in range(r0, r1) for c in range(c0, c1))
    all_cells = {(r, c) for r in range(rows) for c in range(columns)} - excluded
    prefix = [0]
    for c in range(columns):
        prefix.append(prefix[-1] + sum((r, c) in all_cells for r in range(rows)))
    if len(all_cells) < fleet:
        raise ValueError("Not enough searchable cells for the fleet")

    # Minimize squared deviation from the mean load, then from equal band widths.
    states = {0: (0, 0, (0,))}
    for count in range(1, fleet + 1):
        next_states = {}
        for right in range(count, columns - (fleet - count) + 1):
            candidates = []
            for left, (load_cost, width_cost, cuts) in states.items():
                if right <= left or prefix[right] == prefix[left]:
                    continue
                load = prefix[right] - prefix[left]
                candidates.append((load_cost + (fleet * load - len(all_cells)) ** 2,
                                   width_cost + (fleet * (right-left) - columns) ** 2,
                                   cuts + (right,)))
            if candidates:
                next_states[right] = min(candidates)
        states = next_states
    if columns not in states:
        raise ValueError("No contiguous split can give every drone searchable work")
    equal = tuple(i * columns // fleet for i in range(fleet + 1))
    balanced = states[columns][2]
    methods = {}
    for mode, cuts in (("equal_width", equal), ("balanced", balanced)):
        bands = []
        for i, (left, right) in enumerate(zip(cuts, cuts[1:]), 1):
            cells = sorted((r, c) for r, c in all_cells if left <= c < right)
            bands.append({"name": f"Drone{i}", "column_start": left, "column_end": right,
                          "load": len(cells), "cells": cells})
        assigned = [cell for band in bands for cell in band["cells"]]
        if set(assigned) != all_cells or len(assigned) != len(all_cells):
            raise RuntimeError("Partition lost or duplicated searchable cells")
        methods[mode] = bands
    return {"area": config, "excluded": sorted(excluded), "searchable_cells": len(all_cells), **methods}


def draw(result, path):
    area = result["area"]
    rows, cols = area["rows"], area["columns"]
    scale = min(29, 350/cols, 340/rows)
    panel = cols * scale + 55
    top = 83
    height = top + rows*scale + 90
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{panel*2+35}" height="{height}">',
           '<rect width="100%" height="100%" fill="#fff"/>',
           '<g font-family="sans-serif" fill="#192c34">',
           '<text x="24" y="30" font-size="21">Search area partition comparison</text>',
           f'<text x="24" y="50" font-size="13">{result["searchable_cells"]} searchable cells · gray = excluded · NED X down, Y right</text>']
    excluded = set(result["excluded"])
    for i, (mode, label) in enumerate((("equal_width", "Equal width"), ("balanced", "Balanced searchable cells"))):
        start = 24 + i * panel
        svg.append(f'<text x="{start}" y="{top-12}" font-size="15">{label}</text>')
        for r, c in excluded:
            svg.append(f'<rect x="{start+c*scale}" y="{top+r*scale}" width="{scale}" height="{scale}" fill="#c7cdd0" stroke="white" stroke-width=".6"/>')
        for index, band in enumerate(result[mode]):
            color = COLORS[index % len(COLORS)]
            for r, c in band["cells"]:
                svg.append(f'<rect x="{start+c*scale}" y="{top+r*scale}" width="{scale}" height="{scale}" fill="{color}" fill-opacity=".34" stroke="white" stroke-width=".6"/>')
            left, right = band["column_start"], band["column_end"]
            svg.append(f'<rect x="{start+left*scale}" y="{top}" width="{(right-left)*scale}" height="{rows*scale}" fill="none" stroke="{color}" stroke-width="2"/>')
        loads = " / ".join(str(band["load"]) for band in result[mode])
        svg.append(f'<text x="{start}" y="{top+rows*scale+24}" font-size="13">Drone workloads: {loads}</text>')
    svg.append("</g></svg>")
    path.write_text("\n".join(svg), encoding="utf-8")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("config", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8-sig"))
    result = split(config)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "partitions.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    draw(result, args.output / "area-comparison.svg")
    print(f'Searchable cells: {result["searchable_cells"]}')
    for mode in ("equal_width", "balanced"):
        print(mode, [band["load"] for band in result[mode]])
