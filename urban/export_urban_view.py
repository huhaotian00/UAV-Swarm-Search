"""Create a standalone Web snapshot from a completed urban simulation."""
import argparse
import base64
import csv
import json
from pathlib import Path

from intent import read
from retask import Dispatch


def export_run(out,mode=None):
    mission = read(out/"routes.json")
    dispatch = Dispatch(mission,out)
    event_log = out/"retask.jsonl"
    events = [json.loads(line) for line in event_log.read_text(encoding="utf-8").splitlines()] if event_log.exists() else []
    assist_path = out/"assist.json"
    assistance = read(assist_path) if assist_path.exists() else None
    wait_path = out/"assist-wait.json"
    wait = read(wait_path) if wait_path.exists() else None
    if mode is None:
        mode = (assistance or wait or {}).get("mode", "none")
    aircraft = {name:dict(track=[],seen=set()) for name in mission["routes"]}
    size = mission["area"]["cell_m"]
    with (out/"trajectory.csv").open(newline="",encoding="utf-8") as log:
        for row in csv.DictReader(log):
            drone = aircraft[row["vehicle"]]
            drone["track"].append([float(row["north"])/size,float(row["east"])/size])
            drone["seen"].add((int(row["row"]),int(row["column"])))
            elapsed = float(row["seconds"])
    measured = set().union(*(drone["seen"] for drone in aircraft.values()))
    expected = set().union(*(set(path) for path in dispatch.routes.values()))
    if measured!=expected:
        raise ValueError("Measured coverage differs from the assigned area")
    if assistance and not set(map(tuple,assistance["cells"]))<=aircraft[assistance["helper"]]["seen"]:
        raise ValueError("Handed-off cells not covered by helper")
    for drone in aircraft.values():
        drone["seen"] = sorted(drone["seen"])
    count = len(measured)
    camera = base64.b64encode((out/"street-final.png").read_bytes()).decode()
    snapshot = dict(coverage=f"{count} / {count}",camera=f"data:image/png;base64,{camera}",
                    state=dict(mission=mission,seconds=elapsed,aircraft=aircraft,events=events,
                               region=mission.get("initial_plan",{}).get("zone") or (events[-1]["zone"] if events else None),
                               assistance=assistance,wait_decision=wait,
                               assist_mode=mode,
                               regions={k:sorted(v[1]) for k,v in dispatch.regions.items()}))
    radio_path = out/"peer-radio.jsonl"
    if radio_path.exists():
        counts = dict(sent=0,delivered=0,dropped=0,stale=0)
        inbox = {name:{} for name in aircraft}
        packets = []
        with radio_path.open(encoding="utf-8") as log:
            for line in log:
                packet = json.loads(line)
                packets.append(packet)
                counts[packet["status"]] += 1
                if packet["status"]=="delivered":
                    inbox[packet["receiver"]][packet["sender"]] = packet
        snapshot["state"].update(radio_counts=counts,inbox=inbox,radio=packets[-30:])
    content = json.dumps(snapshot,ensure_ascii=False).replace("<","\\u003c")
    page = Path(__file__).with_name("urban.html").read_text(encoding="utf-8")
    page = page.replace("<script>","<script type=\"application/json\" id=\"saved-run\">"+content+"</script>\n<script>",1)
    (out/"urban-results.html").write_text(page,encoding="utf-8")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    export_run(parser.parse_args().output)
