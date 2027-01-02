"""Run coverage routes in a dedicated local AirSim Blocks process."""
import argparse
import csv
import itertools
import json
import math
from pathlib import Path
import socket
import subprocess
import time

import airsim
from assist import NORMAL_SPEED, SLOW_SPEED


def run(client, plan, out, control=None):
    area = plan["area"]
    size = area["cell_m"]
    routes = plan["routes"]
    paths = {n: [(area["north_min"]+(r+.5)*size, area["east_min"]+(c+.5)*size)
                 for r,c in route["cells"]] for n, route in routes.items()}
    starts = {name: path[0] for name, path in paths.items()}
    allowed = {n: set(map(tuple, route["cells"])) for n,route in routes.items()}
    grid_paths = {n:list(map(tuple,route["cells"])) for n,route in routes.items()}
    assistance = getattr(control,"assistance",None)
    comparison = assistance is not None or getattr(control,"comparison",False)
    donor_speed = getattr(control,"donor_speed",SLOW_SPEED)
    helper_speed = getattr(control,"helper_speed",NORMAL_SPEED)
    traversal = allowed.copy()
    required = allowed.copy()
    handoff = None

    def replace_path(name, route):
        grid_paths[name] = route
        paths[name] = [(area["north_min"]+(r+.5)*size,area["east_min"]+(c+.5)*size) for r,c in route]
        index[name] = 0
    origin, collision_stamp = {}, {}
    seen = {n: set() for n in paths}
    index = dict.fromkeys(paths, 0)
    distance = dict.fromkeys(paths, 0.)
    previous = {}
    colors = ([0,.75,1,1], [1,.48,.08,1], [.7,.3,1,1])
    if set(client.listVehicles()) != set(paths):
        raise RuntimeError("Simulator vehicles differ from plan")
    def position(n):
        p = client.getMultirotorState(vehicle_name=n).kinematics_estimated.position
        return p.x_val, p.y_val, p.z_val

    altitude = {}
    def plot_routes():
        for i,path in enumerate(paths.values()):
            if len(path)>1:
                client.simPlotLineStrip([airsim.Vector3r(x,y,-.16) for x,y in path],colors[i%len(colors)],6,-1,True)

    plot_routes()
    for i,(n,path) in enumerate(paths.items()):
        origin[n] = position(n)
        client.enableApiControl(True, vehicle_name=n)
        if not client.armDisarm(True, vehicle_name=n):
            raise RuntimeError(f"Arming failed for {n}")
        takeoff_interval = 1.15 if comparison else .65
        if not client.moveByVelocityAsync(0,0,-1.1,2+i*takeoff_interval,vehicle_name=n).get():
            raise RuntimeError(f"Takeoff failed for {n}")
        altitude[n] = position(n)[2]
        client.moveByVelocityZAsync(0,0,altitude[n],30,vehicle_name=n)
        collision_stamp[n] = client.simGetCollisionInfo(vehicle_name=n).time_stamp

    start = time.monotonic()
    min_spacing = math.inf
    min_horizontal_spacing = math.inf
    collision_samples = 0
    with (out/"trajectory.csv").open("w",newline="",encoding="utf-8") as f:
        log = csv.writer(f)
        log.writerow(("seconds","vehicle","north","east","down","row","column","covered"))
        tick_limit = 4500 if comparison and plan.get("extension") else (3000 if comparison else 900)
        for tick in range(tick_limit):
            commands, poses = {}, {}
            cells = {}
            for i,(n,path) in enumerate(paths.items()):
                state = client.getMultirotorState(vehicle_name=n).kinematics_estimated
                p, velocity = state.position,state.linear_velocity
                px,py,pz = p.x_val,p.y_val,p.z_val
                x,y = px-origin[n][0]+starts[n][0], py-origin[n][1]+starts[n][1]
                z = pz-origin[n][2]
                poses[n] = (x,y,z)
                cell = (math.floor((x-area["north_min"])/size),math.floor((y-area["east_min"])/size))
                cells[n] = cell
                contact = client.simGetCollisionInfo(vehicle_name=n)
                collision = contact.has_collided and contact.time_stamp != collision_stamp[n]
                collision_samples += int(collision)
                if cell not in traversal[n] or z > -.5 or collision:
                    raise RuntimeError(f"Invalid airborne sample {n}: {poses[n]} cell={cell}")
                if n in previous:
                    distance[n] += math.dist((x,y),previous[n])
                previous[n] = (x,y)
                if cell not in seen[n]:
                    seen[n].add(cell)
                    client.simPlotPoints([airsim.Vector3r(x,y,-.25)],colors[i%3],15,-1,True)
                if handoff and n==handoff[0] and handoff[1]<=seen[n] and "completed" not in handoff[2]:
                    event = handoff[2]
                    event["completed"] = round(time.monotonic()-start,3)
                    (out/"assist.json").write_text(json.dumps(event,indent=2),encoding="utf-8")
                    control.positions.put(("assist",event.copy()))
                log.writerow((round(time.monotonic()-start,3),n,x,y,z,*cell,len(seen[n])))
                if control:
                    updated = control.sample(n, (x,y), cell, seen[n], round(time.monotonic()-start,3))
                    if updated:
                        replace_path(n,updated)
                        path = paths[n]
                vx = vy = 0.
                if comparison and required[n]<=seen[n]:
                    index[n] = len(path)
                while index[n] < len(path):
                    tx,ty = path[index[n]]
                    dx,dy = tx-x,ty-y
                    gap = math.hypot(dx,dy)
                    if gap > min(.18,size*.2):
                        speed = donor_speed if comparison and n=="Drone2" else helper_speed
                        gain = min(1.2,speed/gap)
                        vx,vy = dx*gain,dy*gain
                        break
                    index[n] += 1
                commands[n] = vx-.85*velocity.x_val,vy-.85*velocity.y_val
            for a,b in itertools.combinations(paths,2):
                min_spacing = min(min_spacing,math.dist(poses[a],poses[b]))
                min_horizontal_spacing = min(min_horizontal_spacing,math.dist(poses[a][:2],poses[b][:2]))
            if min_spacing < 1.:
                raise RuntimeError(f"Minimum spacing crossed: {min_spacing}")
            if assistance:
                change = assistance.choose(grid_paths,index,cells,seen,allowed,round(time.monotonic()-start,3))
                if isinstance(change,dict):
                    control.positions.put(("assist-wait",change))
                elif change:
                    helper,peer,jobs,helper_route,peer_route,event = change
                    traversal[helper] = allowed[helper]|set(helper_route)
                    traversal[peer] = set(peer_route)
                    required[helper] = allowed[helper]|jobs
                    required[peer] = allowed[peer]-jobs
                    replace_path(helper,helper_route)
                    replace_path(peer,peer_route)
                    client.simFlushPersistentMarkers()
                    plot_routes()
                    commands[helper] = commands[peer] = (0,0)
                    handoff = helper,jobs,event
                    control.positions.put(("assist",event.copy()))
            if all(index[n] == len(p) for n,p in paths.items()):
                break
            futures = [client.moveByVelocityZAsync(*commands[n],altitude[n],.22,vehicle_name=n) for n in paths]
            if not all(job.get() for job in futures):
                raise RuntimeError("Blocks search command failed")
        else:
            raise RuntimeError("Search timed out")
    if set().union(*seen.values()) != set().union(*allowed.values()) or (not assistance and seen != allowed):
        raise RuntimeError("Missing sampled cells")
    if handoff and not handoff[1]<=seen[handoff[0]]:
        raise RuntimeError("Helper did not visit every handed-off cell")
    search_seconds = round(time.monotonic()-start,3)
    png = client.simGetImage("Overview",airsim.ImageType.Scene,external=True)
    if not png or not png.startswith(b"\x89PNG"):
        raise RuntimeError("Missing Blocks overview")
    (out/"blocks.png").write_bytes(png)
    if control:
        control.positions.put(("phase","landing"))
    for n in paths:
        if not client.landAsync(timeout_sec=25,vehicle_name=n).get():
            raise RuntimeError(f"Landing failed for {n}")
    if getattr(control,"landing_hold",0):
        time.sleep(control.landing_hold)
    result = dict(covered={n:len(s) for n,s in seen.items()},sampled_distance_m=distance,
                  minimum_spacing_m=min_spacing, search_ticks=tick+1,
                  unique_covered=len(set().union(*seen.values())),
                  minimum_horizontal_spacing_m=min_horizontal_spacing,collision_samples=collision_samples,
                  search_seconds=search_seconds,
                  cruise_command_mps={n:donor_speed if comparison and n=="Drone2" else helper_speed for n in paths})
    (out/"measured.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
    print(result)


def launch(routes_file, blocks, prepare_scene=None, control=None):
    out = routes_file.resolve().parent
    plan = json.loads(routes_file.read_text(encoding="utf-8"))
    a = plan["area"]
    with socket.socket() as probe:
        probe.bind(("127.0.0.1",0))
        port = probe.getsockname()[1]
    settings = dict(SettingsVersion=1.2,SimMode="Multirotor",LocalHostIp="127.0.0.1",
                    ApiServerPort=port,Vehicles={},ExternalCameras={})
    for n,route in plan["routes"].items():
        r,c = route["cells"][0]
        settings["Vehicles"][n] = dict(VehicleType="SimpleFlight",X=a["north_min"]+(r+.5)*a["cell_m"],
                                       Y=a["east_min"]+(c+.5)*a["cell_m"],Z=0)
    settings["ExternalCameras"]["Overview"] = dict(X=a["north_min"]+a["rows"]*a["cell_m"]/2,
        Y=a["east_min"]+a["columns"]*a["cell_m"]/2,Z=-max(22,max(a["rows"],a["columns"])*a["cell_m"]*2),
        Pitch=-89,Yaw=0,Roll=0,CaptureSettings=[dict(ImageType=0,Width=960,Height=540,FOV_Degrees=55)])
    settings["ExternalCameras"].update(plan.get("cameras",{}))
    config = out/"settings.json"
    config.write_text(json.dumps(settings,indent=2),encoding="utf-8")
    proc = subprocess.Popen([str(blocks),f"-settings={config}","-unattended","-windowed","-ResX=960",
                             "-ResY=540",f"-abslog={out/'Blocks.log'}"],cwd=blocks.parent)
    try:
        for _ in range(90):
            if proc.poll() is not None:
                raise RuntimeError("Blocks exited before RPC startup")
            try:
                with socket.create_connection(("127.0.0.1",port),timeout=1):
                    break
            except OSError:
                time.sleep(1)
        else:
            raise RuntimeError("Blocks RPC startup timed out")
        time.sleep(4)
        client = airsim.MultirotorClient(ip="127.0.0.1",port=port,timeout_value=30)
        if prepare_scene:
            prepare_scene(client, plan, out)
        if control is None:
            run(client,plan,out)
        else:
            run(client,plan,out,control)
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=15)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("routes",type=Path)
    cli.add_argument("blocks",type=Path)
    args = cli.parse_args()
    launch(args.routes,args.blocks)
