"""Accept only plans staying in each drone's original three-drone test strip."""
import argparse
import itertools
import json
from pathlib import Path
import runpy

ROOT = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("source", type=Path)
parser.add_argument("destination", type=Path)
args = parser.parse_args()
config = json.loads((ROOT / "search.json").read_text(encoding="utf-8-sig"))
reference = runpy.run_path(str(ROOT / "plan.py"))["build_plan"](config)
candidate = json.loads(args.source.read_text(encoding="utf-8-sig"))
if not isinstance(candidate, dict) or candidate.keys() != reference.keys():
    parser.error("the current Blocks test requires the full three-drone fleet")
for name, original in reference.items():
    south_first = [point for _, lane in itertools.groupby(original, key=lambda p: p["column"])
                   for point in reversed(list(lane))]
    if candidate[name] not in (original, south_first):
        parser.error(f"{name} must keep its original strip and use a supported sweep")
route_order = list(candidate)
args.destination.write_text(json.dumps(candidate, indent=2), encoding="utf-8")
print(f"Accepted original strip geometry. Launch order: {', '.join(route_order)}")
