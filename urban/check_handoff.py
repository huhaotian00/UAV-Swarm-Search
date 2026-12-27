"""Check actual post-transfer positions against the two remaining routes."""
import argparse
import csv
import json
from pathlib import Path

from intent import read


def verify(out):
    event = read(out/"assist.json")
    measured = read(out/"measured.json")
    helper, donor = event["helper"],event["peer"]
    paths = {helper:set(map(tuple,event["route"])),donor:set(map(tuple,event["peer_route"]))}
    transferred = set(map(tuple,event["cells"]))
    if paths[helper]&paths[donor] or paths[donor]&transferred:
        raise ValueError("Remaining plans share reserved cells")
    visited = {name:set() for name in paths}
    with (out/"trajectory.csv").open(newline="",encoding="utf-8") as trace:
        for row in csv.DictReader(trace):
            name = row["vehicle"]
            if name in visited and float(row["seconds"])>event["seconds"]:
                visited[name].add((int(row["row"]),int(row["column"])))
    if visited[helper]&visited[donor] or visited[donor]&transferred or not transferred<=visited[helper]:
        raise ValueError("Observed positions conflict with the handoff")
    if measured["collision_samples"] or "completed" not in event:
        raise ValueError("Collision or incomplete handoff")
    return dict(transferred=len(transferred),planned_overlap=0,observed_overlap=0,donor_revisits=0,
                collision_samples=measured["collision_samples"],unique_covered=measured["unique_covered"],
                minimum_horizontal_spacing_m=measured["minimum_horizontal_spacing_m"],
                handoff_seconds=event["seconds"],completed_seconds=event["completed"])


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    args = parser.parse_args()
    summary = verify(args.output)
    (args.output/"handoff-verification.json").write_text(json.dumps(summary,indent=2),encoding="utf-8")
    print(summary)
