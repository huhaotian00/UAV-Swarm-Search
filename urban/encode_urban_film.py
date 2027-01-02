"""Encode an edited demonstration from live browser captures."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

import cv2
import numpy as np


def encode(folder,output,start_frame=0,intro=False,real_time=False):
    frames = json.loads((folder/"frames.json").read_text())
    if not frames or frames[-1]["status"]!="complete":
        raise ValueError("No completed flight in recording")
    handoff = next((f["handoff"] for f in frames if f["handoff"] is not None),None)
    finished = next((f["done"] for f in frames if f["done"] is not None),None)
    wait = next((f.get("wait") for f in frames if f.get("wait") is not None),None)
    if (handoff is None or finished is None) and wait is None:
        raise ValueError("Recording is missing autonomous handoff")
    if real_time:
        if frames[0]["status"]!="starting" or not any(f["status"]=="landing" for f in frames):
            raise ValueError("Continuous video must include preflight and landing")
        timestamps = [frame["wall"] for frame in frames]
        if any(b<=a or b-a>3 for a,b in zip(timestamps,timestamps[1:])):
            raise ValueError("Recording timestamps show a discontinuity")
    output.parent.mkdir(parents=True,exist_ok=True)
    temporary = tempfile.NamedTemporaryFile(suffix=".mp4",delete=False)
    temporary.close()
    encoded = Path(temporary.name)
    writer = cv2.VideoWriter(str(encoded),cv2.VideoWriter_fourcc(*"mp4v"),12,(1440,1000))
    if not writer.isOpened():
        raise RuntimeError("MP4 encoder could not open")
    count = 0
    try:
        if intro:
            title = cv2.imdecode(np.fromfile(folder/"intro.jpg",dtype=np.uint8),cv2.IMREAD_COLOR)
            if title is None or title.shape[:2]!=(1000,1440):
                raise ValueError("Invalid preflight title frame")
            for _ in range(54):
                writer.write(title)
            count += 54
        for index,frame in enumerate(frames[start_frame:]):
            image = cv2.imdecode(np.fromfile(folder/frame["name"],dtype=np.uint8),cv2.IMREAD_COLOR)
            if image is None or image.shape[:2]!=(1000,1440):
                raise ValueError(f"Invalid screenshot: {frame['name']}")
            time = frame["seconds"]
            repetitions = 3 if time<=8 or abs(time-(handoff or wait or 0))<=8 or abs(time-(finished or 0))<=6 else 1
            if frame["status"]=="complete":
                repetitions = 10
            if real_time:
                boundary = (timestamps[index+1] if index+1<len(timestamps) else timestamps[-1]+.4)
                repetitions = round((boundary-timestamps[0])*12)-count
            for _ in range(repetitions):
                writer.write(image)
                count += 1
    finally:
        writer.release()
    video = cv2.VideoCapture(str(encoded))
    try:
        if int(video.get(cv2.CAP_PROP_FRAME_COUNT))!=count:
            raise ValueError("Written frame count differed")
        for _ in range(count):
            if not video.read()[0]:
                raise ValueError("The exported video could not be decoded fully")
    finally:
        video.release()
    shutil.copyfile(encoded,output)
    encoded.unlink()
    return dict(frames=count,seconds=round(count/12,2),handoff=handoff,handoff_complete=finished)


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("frames",type=Path)
    cli.add_argument("output",type=Path)
    cli.add_argument("--start-frame",type=int,default=0)
    cli.add_argument("--intro",action="store_true")
    cli.add_argument("--real-time",action="store_true")
    args = cli.parse_args()
    if args.real_time and (args.start_frame or args.intro):
        cli.error("--real-time cannot be combined with edits")
    print(json.dumps(encode(args.frames,args.output,args.start_frame,args.intro,args.real_time)))
