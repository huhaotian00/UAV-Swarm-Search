"""Summarize the four recorded Blocks runs and plot observed grid coverage."""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"
BASE = ROOT.parent / "baseline" / "output"
RUNS = [
    ("Rule / normal", BASE / "swarm-normal"),
    ("Rule / lossy", BASE / "swarm-lossy"),
    ("R3 priority / normal", OUT / "blocks-priority"),
    ("R3 priority / lossy", OUT / "blocks-priority-lossy"),
]
COLORS = ("#176a51", "#1a719e", "#ae491d", "#7037a2")


def load_csv(directory, name):
    with (directory / name).open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


records, curves = [], []
for name, directory in RUNS:
    audit = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    events = load_csv(directory, "events.csv")
    messages = load_csv(directory, "messages.csv")
    finish = float(next(row["seconds"] for row in events if row["kind"] == "search_complete"))
    visits = [float(row["seconds"]) for row in events if row["kind"] == "cell_covered"]
    curves.append((visits, finish))
    records.append({
        "scenario": name,
        "launch_order": " > ".join(row["vehicle"] for row in events if row["kind"] == "takeoff_start"),
        "grid_cells": audit["covered_cells"],
        "targets": len(audit["targets_found"]),
        "t3_discovery_s": next(row["seconds"] for row in events if row["kind"] == "target_found" and row["detail"] == "T3"),
        "search_complete_s": finish,
        "min_separation_m": round(audit["minimum_distance_m"], 3),
        "airborne_collision_flags": len(audit["airborne_collision_flags"]),
        "dropped_messages": sum(row["status"] == "dropped" for row in messages),
    })

with (OUT / "comparison.csv").open("w", newline="", encoding="utf-8") as stream:
    writer = csv.DictWriter(stream, records[0].keys())
    writer.writeheader()
    writer.writerows(records)

x0, y0, width, height = 65, 305, 610, 235
xmax = max(finish for _, finish in curves)
svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="720" height="410">',
       '<rect width="100%" height="100%" fill="white"/>',
       '<g font-family="sans-serif" fill="#18242a">',
       '<text x="24" y="27" font-size="20">Observed grid coverage</text>',
       '<text x="24" y="47" font-size="12">One run per condition · times include staggered takeoff</text>']
for count in (0, 6, 12, 18, 24):
    y = y0 - height * count / 24
    svg.append(f'<path d="M{x0} {y}h{width}" stroke="#c7d1d6"/>')
    svg.append(f'<text x="{x0-32}" y="{y+4}" font-size="12">{count}</text>')
for index, ((name, _), (visits, finish), color) in enumerate(zip(RUNS, curves, COLORS, strict=True)):
    path = [f"M{x0},{y0}"]
    for count, second in enumerate(visits, 1):
        path.append(f"H{x0+width*second/xmax:.2f} V{y0-height*count/24:.2f}")
    path.append(f"H{x0+width*finish/xmax:.2f}")
    dashed = ' stroke-dasharray="5 4"' if "lossy" in name else ""
    svg.append(f'<path d="{" ".join(path)}" fill="none" stroke="{color}" stroke-width="2"{dashed}/>')
    svg.append(f'<text x="{x0+(index%2)*270}" y="{369+(index//2)*20}" fill="{color}" font-size="13">{name}</text>')
for second in range(0, int(xmax) + 1, 3):
    x = x0 + width * second / xmax
    svg.append(f'<text x="{x:.1f}" y="325" text-anchor="middle" font-size="12">{second}</text>')
svg.extend(['<text x="365" y="345" text-anchor="middle" font-size="12">Elapsed seconds</text>', '</g></svg>'])
(OUT / "coverage-comparison.svg").write_text("\n".join(svg), encoding="utf-8")
