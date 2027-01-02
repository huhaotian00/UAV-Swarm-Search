"""Local Web console for the AirSim street-grid simulation."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import queue
import threading
import time
import webbrowser

import airsim

from city import city_plan, place_buildings
from intent import dump, read
from retask import Dispatch, remaining_route, resolve
from peer_radio import PeerRadio
from assist import Assistance, NORMAL_SPEED, SLOW_SPEED
from simulator import launch
from route_planning import coverage_route
from model_plan import resolve_plan

HERE = Path(__file__).resolve().parent


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("blocks",type=Path)
    cli.add_argument("output",type=Path)
    source = cli.add_mutually_exclusive_group(required=True)
    source.add_argument("--replay",type=Path)
    source.add_argument("--openai-model")
    source.add_argument("--remote-model",help="Exact model ID of the existing P600 inference server")
    cli.add_argument("--model-endpoint",default="http://127.0.0.1:18081/v1")
    cli.add_argument("--task",help="Initial search instruction for OpenAI")
    cli.add_argument("--port",type=int,default=8765)
    cli.add_argument("--open",action="store_true")
    cli.add_argument("--exit-when-done",action="store_true")
    cli.add_argument("--capture-hold",type=float,default=0,help="Keep the final state visible before automatic shutdown")
    cli.add_argument("--capture-ready",type=Path,help="Wait for the recorder before takeoff")
    cli.add_argument("--radio-delay",type=float,default=.8,help="Mean simulated delivery time in seconds")
    cli.add_argument("--radio-loss",type=float,default=0,help="Simulated packet loss probability")
    policy = cli.add_mutually_exclusive_group()
    policy.add_argument("--assist-mode",choices=("none","rule","gain"))
    cli.add_argument("--extension",action="store_true",help="Use the extra block and its two entrances")
    cli.add_argument("--close-short",action="store_true")
    cli.add_argument("--time-calibration",type=Path)
    cli.add_argument("--extension-last",action="store_true",help="Complete original blocks before extension coverage and support")
    cli.add_argument("--donor-speed",type=float,default=SLOW_SPEED,help="Drone2 commanded search speed in m/s")
    cli.add_argument("--helper-speed",type=float,default=NORMAL_SPEED,help="Drone1 and Drone3 commanded search speed in m/s")
    args = cli.parse_args()
    if not SLOW_SPEED<=args.donor_speed<=args.helper_speed<=1.5:
        cli.error("Require 0.25 <= donor speed <= helper speed <= 1.5 m/s")
    if not 0<=args.radio_delay<=10 or not 0<=args.radio_loss<=1:
        cli.error("Radio delay must be between 0 and 10 and loss between 0 and 1")
    if args.openai_model and not os.getenv("OPENAI_API_KEY"):
        cli.error("Set OPENAI_API_KEY before starting online mode")
    if (args.openai_model or args.remote_model) and not (args.task and args.task.strip()):
        cli.error("A live model requires an initial --task")
    mission = city_plan(args.extension,args.close_short)
    calibration = read(args.time_calibration) if args.time_calibration else None
    args.output.mkdir(parents=True,exist_ok=False)
    dispatch = Dispatch(mission,args.output)
    replay = read(args.replay) if args.replay else None
    task = replay["task"] if replay else args.task
    model_intent = receipt = None
    if args.remote_model:
        model_intent,receipt = resolve_plan(task,args.model_endpoint,args.remote_model,mission,dispatch.regions,args.output)
        zone = model_intent['priority_zone']
        if args.extension_last and model_intent['coverage_order']!='core_then_annex':
            raise ValueError('Model coverage order differs from the requested experimental configuration')
        args.extension_last = model_intent['coverage_order']=='core_then_annex'
        if model_intent['constraints']['donor_speed_mps']!=args.donor_speed or model_intent['constraints']['helper_speed_mps']!=args.helper_speed:
            raise ValueError('Model speed interpretation differs from the requested experimental configuration')
        args.donor_speed = float(model_intent['constraints']['donor_speed_mps'])
        args.helper_speed = float(model_intent['constraints']['helper_speed_mps'])
    else:
        zone = (replay["zone"] if replay else resolve(task,"https://api.openai.com/v1/chat/completions",
                                                    args.openai_model,list(dispatch.regions)))
    if zone not in dispatch.regions:
        cli.error("Invalid initial priority region")
    owner,targets = dispatch.regions[zone]
    path = dispatch.routes[owner]
    priority_path = remaining_route(path,path[0],{path[0]},targets)
    steps = [(b[0]-a[0],b[1]-a[1]) for a,b in zip(priority_path,priority_path[1:])]
    mission["routes"][owner].update(cells=priority_path,axis="priority",
        length_m=len(steps)*mission["area"]["cell_m"],turns=sum(a!=b for a,b in zip(steps,steps[1:])))
    mission["routes"][owner].pop("alternatives",None)
    if args.extension_last:
        if not args.extension:
            cli.error("--extension-last requires --extension")
        original = list(map(tuple,mission["routes"]["Drone2"]["cells"]))
        first_phase = {c for c in original if c[0]<10}
        planned = coverage_route(original,original[0],{original[0]},first_phase,first_phase)
        mission["routes"]["Drone2"].update(cells=planned,axis="extension-last",
            length_m=(len(planned)-1)*mission["area"]["cell_m"])
    initial = dict(task=task,zone=zone,vehicle=owner,source="offline-replay" if replay else "openai")
    if model_intent:
        initial.update(source='p600-live',model=Path(args.remote_model).name,
            model_elapsed_ms=receipt['elapsed_ms'],validated_intent=model_intent)
    if args.extension_last:
        initial["execution_order"] = "core-then-annex"
    mission["initial_plan"] = initial
    dump(args.output/"initial-plan.json",initial)
    dispatch = Dispatch(mission,args.output)
    dispatch.radio = PeerRadio(dispatch.routes,args.output/"peer-radio.jsonl",
                               args.radio_delay,args.radio_loss,4104)
    mode = args.assist_mode or "gain"
    dispatch.comparison = True
    dispatch.donor_speed = args.donor_speed
    dispatch.helper_speed = args.helper_speed
    dispatch.assistance = Assistance(dispatch.radio,args.output,mode,mission["area"]["cell_m"],
                                     args.donor_speed,args.helper_speed,calibration) if mode in ("rule","gain") else None
    if args.extension_last and dispatch.assistance:
        dispatch.assistance.target_scope = {c for c in dispatch.routes["Drone2"] if c[0]>=10}
    routes = args.output/"routes.json"
    dump(routes,mission)
    lock = threading.Lock()
    stop_camera = threading.Event()
    frame = None
    failure = []
    state = dict(status="starting",seconds=0,aircraft={},events=[],region=zone,notice="",assist_mode=mode,
                 radio=[],inbox={n:{} for n in dispatch.routes},radio_counts=dict(sent=0,delivered=0,dropped=0,stale=0))
    regions = {key:sorted(value[1]) for key,value in dispatch.regions.items()}

    def drain():
        area = mission["area"]
        while True:
            try:
                kind,*values = dispatch.positions.get_nowait()
            except queue.Empty:
                return
            if kind=="sample":
                name,point,seen,seconds = values
                drone = state["aircraft"].setdefault(name,dict(track=[],seen=[]))
                drone["track"].append([point[0]/area["cell_m"],point[1]/area["cell_m"]])
                drone["seen"] = seen
                state["seconds"] = seconds
            elif kind=="radio":
                event = values[0]
                state["radio"].append(event)
                del state["radio"][:-30]
                state["radio_counts"][event["status"]] += 1
                if event["status"]=="delivered":
                    state["inbox"][event["receiver"]][event["sender"]] = event
            elif kind=="assist":
                state["assistance"] = values[0]
            elif kind=="assist-wait":
                state["wait_decision"] = values[0]
            elif kind=="phase":
                state["status"] = values[0]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):
            pass

        def send(self,body,kind="application/json; charset=utf-8",status=200):
            self.send_response(status)
            self.send_header("Content-Type",kind)
            self.send_header("Content-Length",str(len(body)))
            self.send_header("Cache-Control","no-store")
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError):
                pass

        def reply(self,data,status=200):
            self.send(json.dumps(data,ensure_ascii=False).encode(),status=status)

        def do_GET(self):
            if self.path=="/":
                self.send((HERE/"urban.html").read_bytes(),"text/html; charset=utf-8")
            elif self.path=="/state":
                with lock:
                    drain()
                    self.reply(dict(state,mission=mission,regions=regions))
            elif self.path=="/camera" and frame:
                self.send(frame,"image/png")
            else:
                self.reply({"error":"Not found"},404)

    server = ThreadingHTTPServer(("127.0.0.1",args.port),Handler)

    def prepare(client,plan,out):
        place_buildings(client,plan,out)
        port = read(out/"settings.json")["ApiServerPort"]
        def capture():
            nonlocal frame
            overview = airsim.VehicleClient(ip="127.0.0.1",port=port,timeout_value=5)
            while not stop_camera.is_set():
                try:
                    image = overview.simGetImage("StreetView",airsim.ImageType.Scene,external=True)
                except Exception:
                    return
                if image and image.startswith(b"\x89PNG"):
                    first = frame is None
                    frame = image
                    if first:
                        (out/"street-view.png").write_bytes(image)
                stop_camera.wait(.3)
        threading.Thread(target=capture,daemon=True).start()
        if args.capture_ready:
            deadline = time.monotonic()+60
            while not args.capture_ready.exists():
                if time.monotonic()>deadline:
                    raise TimeoutError("Recorder did not confirm the preflight view")
                time.sleep(.1)
            time.sleep(5)
            dispatch.landing_hold = 2
        with lock:
            state["status"] = "search"

    def fly():
        try:
            launch(routes,args.blocks,prepare,dispatch)
            with lock:
                drain()
                state["status"] = "complete"
        except Exception as exc:
            failure.append(exc)
            with lock:
                state.update(status="error",notice=str(exc))
        finally:
            stop_camera.set()
            if frame:
                (args.output/"street-final.png").write_bytes(frame)
            if args.exit_when_done:
                if args.capture_hold>0:
                    time.sleep(args.capture_hold)
                server.shutdown()

    url = f"http://127.0.0.1:{server.server_port}"
    print(url,flush=True)
    if args.open:
        webbrowser.open(url)
    worker = threading.Thread(target=fly)
    worker.start()
    try:
        server.serve_forever()
    finally:
        server.server_close()
        worker.join()
    if failure:
        raise failure[0]


if __name__=="__main__":
    main()
