"""Validated live mission intent with complete, local inference receipts."""
import hashlib
import json
from pathlib import Path
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

MODEL_FAMILY = "Qwen2.5-VL-3B-Instruct"


def request_json(endpoint, body=None, timeout=90):
    url=urlsplit(endpoint)
    if url.username or url.password or url.query or url.fragment:
        raise ValueError("Endpoint must not contain credentials or query parameters")
    if url.scheme!='https' and not (url.scheme=='http' and url.hostname in ('127.0.0.1','localhost')):
        raise ValueError("Use HTTPS or an SSH-tunneled loopback endpoint")
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):return None
    req=Request(endpoint,data=json.dumps(body,ensure_ascii=False).encode('utf-8') if body is not None else None,
                headers={'Content-Type':'application/json'})
    with build_opener(NoRedirect()).open(req,timeout=timeout) as reply:
        data=reply.read(256001)
    if len(data)>256000:raise ValueError('Model response too large')
    return json.loads(data)


def resolve_plan(task, endpoint, model, mission, regions, out):
    started=time.time()
    clock=time.perf_counter()
    identity=request_json(endpoint+'/models',timeout=12)
    ids=[m['id'] for m in identity.get('data',[])]
    if model not in ids or MODEL_FAMILY not in model:
        raise ValueError('Requested Qwen model identity not present in server model list')
    constraints=dict(type='object',additionalProperties=False,
        properties=dict(avoid_known_obstacles=dict(type='boolean',const=True),
            disjoint_handoff=dict(type='boolean',const=True),
            donor_speed_mps=dict(type='number',minimum=1,maximum=1.5),
            helper_speed_mps=dict(type='number',minimum=1,maximum=1.5)),
        required=['avoid_known_obstacles','disjoint_handoff','donor_speed_mps','helper_speed_mps'])
    schema=dict(type='object',additionalProperties=False,properties=dict(
        priority_zone=dict(type='string',enum=list(regions)),
        available_drones=dict(type='array',items=dict(type='string',enum=list(mission['routes'])),minItems=3,maxItems=3),
        coverage_order=dict(type='string',enum=['core_then_annex','priority_then_remaining']),
        constraints=constraints),required=['priority_zone','available_drones','coverage_order','constraints'])
    context=dict(region_ids=list(regions),available_drones=list(mission['routes']),
        searchable_cells=len(set().union(*(set(map(tuple,r['cells'])) for r in mission['routes'].values()))),
        entrances=mission.get('extension',{}).get('entrances',[]),
        short_entrance_closed=bool(mission.get('extension')) and (10,7) not in set().union(*(set(map(tuple,r['cells'])) for r in mission['routes'].values())))
    prompt=('Parse the user mission into JSON only. Do not generate waypoints or experiment results. '
            'Use the exact region IDs. 主街区后邻接街区 means core_then_annex. '
            'Use all available aircraft when requested. Preserve speed values in metres per second. '
            'Known obstacles must be avoided and handoff routes must be disjoint. '
            'The local validated coverage planner computes physical routes from your intent.')
    body=dict(model=model,temperature=0,seed=4104,max_tokens=512,
        messages=[dict(role='system',content=prompt),dict(role='user',content=task+'\nMap context: '+json.dumps(context,ensure_ascii=False))],
        response_format=dict(type='json_schema',json_schema=dict(name='uav_mission',strict=True,schema=schema)))
    receipt=dict(source='p600-live',requested_model=model,model_identity=identity,
        task=task,request=body,started_unix=started,request_sha256=hashlib.sha256(json.dumps(body,ensure_ascii=False,sort_keys=True).encode()).hexdigest())
    try:
        response=request_json(endpoint+'/chat/completions',body)
        receipt['response']=response
        content=response['choices'][0]['message']['content']
        intent=json.loads(content)
        if set(intent)!=set(schema['required']):raise ValueError('Unexpected intent fields')
        if intent['priority_zone'] not in regions:raise ValueError('Invalid priority zone')
        explicit=[zone for zone in regions if zone in task]
        if len(explicit)==1 and intent['priority_zone']!=explicit[0]:
            raise ValueError('Model priority differs from the explicit user instruction')
        if len(intent['available_drones'])!=3 or set(intent['available_drones'])!=set(mission['routes']):
            raise ValueError('Expected all three available aircraft exactly once')
        if intent['coverage_order'] not in ('core_then_annex','priority_then_remaining'):
            raise ValueError('Unsupported coverage order')
        c=intent['constraints']
        if set(c)!=set(constraints['required']) or c['avoid_known_obstacles'] is not True or c['disjoint_handoff'] is not True:
            raise ValueError('Required planning constraints missing')
        if any(type(c[k]) not in (int,float) or not 1<=c[k]<=1.5 for k in ('donor_speed_mps','helper_speed_mps')):
            raise ValueError('Invalid command speed')
        if c['helper_speed_mps']<c['donor_speed_mps']:raise ValueError('Invalid speed ordering')
        if response.get('model') not in (model,Path(model).name):
            raise ValueError('Response model identity differs from request')
        if response['choices'][0].get('finish_reason')!='stop':raise ValueError('Model output did not finish normally')
        receipt.update(validated_intent=intent,returned_model=response['model'],success=True)
        return intent,receipt
    except Exception as error:
        receipt.update(success=False,error=str(error))
        raise
    finally:
        receipt['elapsed_ms']=round((time.perf_counter()-clock)*1000,2)
        (out/'model-call.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
