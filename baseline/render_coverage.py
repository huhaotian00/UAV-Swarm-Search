"""Render the observed grid and sampled routes as a standalone SVG."""
import argparse
import csv
from html import escape
import json
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("output", type=Path, nargs="+")
for directory in parser.parse_args().output:
    config = json.loads(Path(__file__).with_name("search.json").read_text(encoding="utf-8-sig"))
    with (directory / "coverage.csv").open(newline="", encoding="utf-8") as f:
        grid = list(csv.DictReader(f))
    with (directory / "trajectory.csv").open(newline="", encoding="utf-8") as f:
        route = [row for row in csv.DictReader(f) if row["phase"] == "search"]
    report = json.loads((directory / "summary.json").read_text())
    scale, left, top = 66, 65, 62
    width = left + config["columns"] * scale + 42
    height = top + config["rows"] * scale + 62
    cell = config["cell_m"]
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">',
           '<rect width="100%" height="100%" fill="#fff"/>',
           '<g font-family="sans-serif" fill="#17232b">',
           f'<text x="18" y="28" font-size="19">Observed coverage · {escape(report["profile"])}</text>',
           f'<text x="18" y="48" font-size="12">{report["covered_cells"]}/{report["total_cells"]} cells sampled · X ↓ · Y →</text>']
    for row in grid:
        x = left + int(row["column"]) * scale
        y = top + int(row["row"]) * scale
        fill = "#dff0e4" if row["covered"] == "1" else "#f5f6f7"
        svg.append(f'<rect x="{x}" y="{y}" width="{scale}" height="{scale}" fill="{fill}" stroke="#acb7bd"/>')
    for index, (name, color) in enumerate(zip(sorted(report["waypoints"]), ("#036880", "#924513", "#6435a1"))):
        points = [(left + (float(row["y_m"]) - config["east_min"]) / cell * scale,
                   top + (float(row["x_m"]) - config["north_min"]) / cell * scale)
                  for row in route if row["name"] == name]
        pairs = " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
        svg.append(f'<polyline points="{pairs}" fill="none" stroke="{color}" stroke-width="3"/>')
        if points:
            x, y = points[0]
            svg.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="4" fill="{color}"/>')
        svg.append(f'<text x="{left+index*120}" y="{height-23}" fill="{color}" font-size="13">{escape(name)}</text>')
    svg.append("</g></svg>")
    (directory / "coverage.svg").write_text("\n".join(svg), encoding="utf-8")
