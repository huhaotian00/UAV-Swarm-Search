"""Fit per-segment execution times from an earlier completed baseline."""
import csv
import json
from pathlib import Path
import sys
from intent import read

folder = Path(sys.argv[1])
mission = read(folder/"routes.json")
measured = read(folder/"measured.json")
rows = list(csv.DictReader((folder/"trajectory.csv").open()))
result = {}
for name,route in mission["routes"].items():
    targets = set(map(tuple,route["cells"]))
    prefix = set()
    steps = 0
    for index,cell in enumerate(map(tuple,route["cells"])):
        prefix.add(cell)
        if prefix==targets:
            steps = index
            break
    complete = next(float(r["seconds"]) for r in rows if r["vehicle"]==name and int(r["covered"])==len(targets))
    speed = str(measured["cruise_command_mps"][name])
    result.setdefault(speed,[]).append(complete/max(1,steps))
coefficients = {speed:sum(samples)/len(samples) for speed,samples in result.items()}
summary=dict(seconds_per_step=coefficients,source=folder.name)
if (folder/"model-call.json").exists():
    call=read(folder/"model-call.json")
    if not call.get("success"):
        raise ValueError("Calibration source must have a successful model call")
    summary.update(source_model=Path(call["returned_model"]).name,
                   source_request_sha256=call["request_sha256"],source_is_live=True)
Path(sys.argv[2]).write_text(json.dumps(summary,indent=2),encoding="utf-8")
print(coefficients)
