"""Staggered street scene with verified buildings and utility poles."""
import json
import math

import airsim

from coverage_routes import plan
from partition import split


def city_plan():
    buildings = [
        ((1,3,1,3),(-.10,.13),(1.85,1.10),-23,6),
        ((5,7,1,3),(.15,-.10),(1.40,1.60),17,9),
        ((2,4,5,7),(.05,-.13),(1.65,1.25),28,10),
        ((6,8,5,7),(-.16,.10),(1.60,1.35),-13,5),
        ((1,3,9,11),(.15,.13),(1.30,1.75),-26,7),
        ((4,6,9,11),(-.15,-.13),(1.75,1.14),20,8),
        ((8,10,1,2),(.00,.08),(1.45,.66),12,4.5),
        ((8,10,6,7),(.09,-.03),(1.48,.72),-14,7.5),
        ((8,10,9,10),(-.16,.03),(1.34,.70),18,5.5),
        ((3,4,10,11),(.04,.01),(.71,.64),-19,4),
    ]
    poles = [(4,2,2.9),(0,6,3.5),(6,9,2.7)]
    size = 1.25
    objects = []
    for i,(rect,offset,widths,yaw,height) in enumerate(buildings,1):
        r0,r1,c0,c1 = rect
        center = ((r0+r1)*size/2+offset[0],(c0+c1)*size/2+offset[1])
        objects.append(dict(name=f"CityBuilding{i}",kind="building",footprint=rect,
                            center=center,widths=widths,yaw=yaw,height=height))
    for i,(r,c,height) in enumerate(poles,1):
        objects.append(dict(name=f"UtilityPole{i}",kind="pole",footprint=(r,r+1,c,c+1),
                            center=((r+.5)*size,(c+.5)*size),widths=(.19,.19),yaw=0,height=height))
    for obj in objects:
        r0,r1,c0,c1 = obj["footprint"]
        a = math.radians(obj["yaw"])
        w,d = obj["widths"]
        rx = (abs(w*math.cos(a))+abs(d*math.sin(a)))/2
        ry = (abs(w*math.sin(a))+abs(d*math.cos(a)))/2
        x,y = obj["center"]
        if not (r0*size<=x-rx and x+rx<=r1*size and c0*size<=y-ry and y+ry<=c1*size):
            raise ValueError(f"Object extends outside its reserved grid: {obj['name']}")
    area = dict(rows=10,columns=12,vehicles=3,cell_m=1.25,north_min=0,east_min=0,
                excluded_rectangles=[list(obj["footprint"]) for obj in objects])
    mission = plan(split(area),"balanced")
    mission["buildings"] = [obj for obj in objects if obj["kind"]=="building"]
    mission["poles"] = [obj for obj in objects if obj["kind"]=="pole"]
    mission["cameras"] = {"StreetView":dict(X=-17,Y=4,Z=-24,Pitch=-43,Yaw=9,Roll=0,
        CaptureSettings=[dict(ImageType=0,Width=960,Height=540,FOV_Degrees=65)])}
    return mission


def place_buildings(client,mission,out):
    if "Cube" not in client.simListAssets():
        raise RuntimeError("Blocks is missing its Cube mesh")
    result = []
    for building in mission["buildings"]+mission["poles"]:
        height = building["height"]
        center = (*building["center"],-height/2)
        scale = (*building["widths"],height)
        orientation = airsim.to_quaternion(0,0,math.radians(building["yaw"]))
        name = client.simSpawnObject(building["name"],"Cube",airsim.Pose(airsim.Vector3r(*center),orientation),
                                     airsim.Vector3r(*scale),False)
        pose = client.simGetObjectPose(name).position
        dims = client.simGetObjectScale(name)
        if not name or math.dist((pose.x_val,pose.y_val,pose.z_val),center)>.02 or math.dist(
            (dims.x_val,dims.y_val,dims.z_val),scale
        )>.02:
            raise RuntimeError(f"Could not verify {building['name']}")
        result.append(dict(name=name,kind=building["kind"],center=center,dimensions=scale,yaw=building["yaw"]))
        if building["kind"]=="pole":
            arm = client.simSpawnObject(name+"Arm","Cube",
                airsim.Pose(airsim.Vector3r(center[0],center[1],-.89*height)),
                airsim.Vector3r(.14,.70,.12),False)
            if not arm:
                raise RuntimeError(f"Could not place crossarm for {name}")
    (out/"scene.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
