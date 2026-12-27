"""Resolve a mid-flight priority and replan within the assigned simulator band."""
import json
import os
import queue
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from detour import shortest
from intent import parse


def remaining_route(original, current, visited, priority):
    allowed = set(original)
    pending = list(dict.fromkeys(cell for cell in original if cell not in visited))
    path = [current]
    for goal in sorted(pending, key=lambda cell: cell not in priority):
        path.extend(shortest(path[-1], goal, allowed))
    return path


def resolve(task, endpoint, model, regions):
    url = urlsplit(endpoint)
    if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError("请输入 HTTPS Chat Completions 完整地址")
    openai = endpoint == "https://api.openai.com/v1/chat/completions"
    key = os.environ["OPENAI_API_KEY" if openai else "UAV_MODEL_API_KEY"]
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    prompt = (
        "Extract one priority zone for a simulated survey. Return only a JSON object "
        'with the single key "priority_zone". Use null if no unique zone is specified. '
        "After the priority zone, remaining coverage always resumes. "
        f"Allowed zones: {json.dumps(regions, ensure_ascii=False)}"
    )
    body = dict(model=model, temperature=0, messages=[
        dict(role="system",content=prompt),dict(role="user",content=task)])
    if openai:
        body.pop("temperature")
        body["response_format"] = {"type":"json_schema","json_schema":{
            "name":"priority_change","strict":True,"schema":{
                "type":"object","properties":{"priority_zone":{"type":["string","null"],"enum":[*regions,None]}},
                "required":["priority_zone"],"additionalProperties":False}}}
    req = Request(endpoint,data=json.dumps(body).encode(),
                  headers={"Authorization":f"Bearer {key}","Content-Type":"application/json"})
    with build_opener(NoRedirect()).open(req,timeout=12) as response:
        payload = response.read(128001)
    if len(payload)>128000:
        raise ValueError("模型响应过大")
    raw = parse(payload)["choices"][0]["message"]["content"]
    result = parse(raw)
    if not isinstance(result,dict) or set(result)!={"priority_zone"} or result["priority_zone"] not in regions:
        raise ValueError("未识别到唯一的有效区域")
    return result["priority_zone"]


class Dispatch:
    def __init__(self, plan, out):
        self.routes = {name:list(map(tuple,route["cells"])) for name,route in plan["routes"].items()}
        self.rows = plan["area"]["rows"]
        self.regions = {f"R{i}-{side}":(name,{cell for cell in path if (cell[0]<self.rows//2)==north})
                        for i,(name,path) in enumerate(self.routes.items(),1)
                        for side,north in (("北区",True),("南区",False))}
        self.regions = {key:value for key,value in self.regions.items() if value[1]}
        self.requests = queue.SimpleQueue()
        self.positions = queue.SimpleQueue()
        self.pending = None
        self.out = out
        self.radio = None

    def sample(self, name, position, cell, seen, elapsed):
        self.positions.put(("sample",name,position,tuple(seen),elapsed))
        if self.radio:
            owned = set(self.routes[name])
            for event in self.radio.sample(name,elapsed,len(seen & owned),len(owned)):
                self.positions.put(("radio",event))
        if getattr(getattr(self,"assistance",None),"used",False):
            return None
        if self.pending is None:
            try:
                self.pending = self.requests.get_nowait()
            except queue.Empty:
                return None
        zone,task,source = self.pending
        owner, priority = self.regions[zone]
        if name != owner:
            return None
        self.pending = None
        route = remaining_route(self.routes[name],cell,seen,priority) if priority-seen else None
        event = dict(zone=zone,task=task,source=source,vehicle=name,position=position,
                     cell=cell,seconds=elapsed,covered=len(seen),route=route)
        with (self.out/"retask.jsonl").open("a",encoding="utf-8") as file:
            file.write(json.dumps(event,ensure_ascii=False)+"\n")
        self.positions.put(("retask",event))
        return route
