"""Compare safe, coverage-aware rule handoff candidates."""
import json
from functools import lru_cache

from detour import shortest
from route_planning import coverage_route

SLOW_SPEED = .25
NORMAL_SPEED = .68
MAX_TRANSFER_CELLS = 10

def projected_finish(donor_steps, helper_steps, retained_steps, cell_size, donor_speed, helper_speed=NORMAL_SPEED):
    without = donor_steps*cell_size/donor_speed
    with_help = max(helper_steps*cell_size/helper_speed,retained_steps*cell_size/donor_speed)
    return without,with_help


def shortest_visit(start, targets, traversable):
    """Find the shortest open walk through a small set of reserved targets."""
    points = [start,*targets]
    legs = {(i,j):shortest(source,target,traversable)
            for i,source in enumerate(points) for j,target in enumerate(points)
            if j and i!=j}

    @lru_cache(None)
    def solve(current, pending):
        if not pending:
            return 0,()
        candidates = []
        for j in range(1,len(points)):
            bit = 1<<(j-1)
            if pending&bit:
                remaining, order = solve(j,pending^bit)
                candidates.append((len(legs[current,j])+remaining,(j,*order)))
        return min(candidates)

    _, order = solve(0,(1<<len(targets))-1)
    path = [start]
    current = 0
    for following in order:
        path.extend(legs[current,following])
        current = following
    return path


class Assistance:
    def __init__(self, radio, output, mode="gain", cell_size=1.25, donor_speed=SLOW_SPEED,
                 helper_speed=NORMAL_SPEED, calibration=None):
        self.radio = radio
        self.output = output
        self.mode = mode
        self.used = False
        self.cell_size = cell_size
        self.donor_speed = donor_speed
        self.helper_speed = helper_speed
        self.calibration = calibration
        self.last_proposal = None
        self.target_scope = None

    def choose(self, paths, indices, cells, seen, allowed, elapsed):
        if self.used:
            return None
        choices = []
        blocked_proposals = []
        candidates = []
        for helper,path in paths.items():
            if indices[helper]!=len(path):
                continue
            for peer,message in self.radio.received[helper].items():
                reported_remaining = message["total"]-message["covered"]
                if peer!="Drone2" or elapsed-message["sent"]>5 or reported_remaining<6:
                    continue
                pending = allowed[peer]-seen[peer]
                if self.target_scope is not None and not pending<=self.target_scope:
                    continue
                remaining = list(dict.fromkeys(c for c in paths[peer][indices[peer]:] if c in pending))
                remaining.extend(sorted(pending-set(remaining)))
                if len(remaining)<6:
                    continue
                for count in range(min(len(remaining)//2,MAX_TRANSFER_CELLS),0,-1):
                    jobs = remaining[-count:]
                    transfer = set(jobs)
                    if cells[peer] in transfer:
                        continue
                    try:
                        retained = [c for c in paths[peer] if c not in transfer]
                        peer_route = coverage_route(retained,cells[peer],seen[peer])
                        helper_space = allowed[helper] | (allowed[peer]-set(peer_route))
                        escort = shortest_visit(cells[helper],jobs,helper_space)
                    except ValueError:
                        candidates.append(dict(helper=helper,peer=peer,count=count,feasible=False,
                            estimated_with=None,reason="no_disjoint_access_route"))
                        if self.target_scope is not None:
                            rate = (self.calibration["seconds_per_step"][str(self.donor_speed)]
                                    if self.calibration else self.cell_size/self.donor_speed)
                            blocked_proposals.append(dict(mode="gain",decision="wait",seconds=elapsed,
                                helper=helper,peer=peer,message_id=message["id"],
                                estimated_without=max(1,len(paths[peer])-indices[peer])*rate,
                                estimated_with=None,reason="no_disjoint_access_route"))
                        continue
                    old_time = max(len(remaining),len(paths[peer])-indices[peer])/self.donor_speed
                    revised = max((len(peer_route)-1)/self.donor_speed,(len(escort)-1)/self.helper_speed)
                    gain = old_time-revised
                    if self.mode=="gain":
                        stop = max((i for i,cell in enumerate(paths[peer])
                                    if cell in pending and i>=indices[peer]),default=indices[peer])
                        old_time,revised = projected_finish(max(len(remaining),stop-indices[peer]+1),
                            len(escort)-1,len(peer_route)-1,self.cell_size,self.donor_speed,self.helper_speed)
                        if self.calibration:
                            rates = self.calibration["seconds_per_step"]
                            donor_rate = rates[str(self.donor_speed)]
                            helper_rate = rates[str(self.helper_speed)]
                            old_time = max(len(remaining),stop-indices[peer]+1)*donor_rate
                            revised = max((len(peer_route)-1)*donor_rate,(len(escort)-1)*helper_rate)
                        gain = old_time-revised
                    choices.append((gain,helper,peer,jobs,escort,peer_route,message,old_time,revised))
                    candidates.append(dict(helper=helper,peer=peer,count=count,feasible=True,
                        helper_metres=(len(escort)-1)*self.cell_size,
                        donor_metres=(len(peer_route)-1)*self.cell_size,
                        estimated_without=old_time,estimated_with=revised,gain=gain))
        if not choices:
            if blocked_proposals:
                event=blocked_proposals[0]
                event["candidates"] = candidates
                key=(event["helper"],event["peer"],event["message_id"])
                if key!=self.last_proposal:
                    self.last_proposal=key
                    (self.output/"assist-wait.json").write_text(json.dumps(event,indent=2),encoding="utf-8")
                    with (self.output/"dispatch-decisions.jsonl").open("a",encoding="utf-8") as log:
                        log.write(json.dumps(event)+"\n")
                    return event
            return None
        if self.mode=="rule":
            selected = min(choices,key=lambda item:(-len(item[3]),len(item[4])))
        else:
            selected = max(choices,key=lambda item:item[0])
        gain,helper,peer,jobs,escort,peer_route,message,old_time,revised = selected
        if self.mode=="gain" and gain<=0:
            proposal = (helper,peer,message["id"])
            if proposal!=self.last_proposal:
                self.last_proposal = proposal
                event = dict(mode="gain",decision="wait",seconds=elapsed,helper=helper,peer=peer,
                             estimated_without=old_time,estimated_with=revised,message_id=message["id"],
                             candidates=candidates)
                (self.output/"assist-wait.json").write_text(json.dumps(event,indent=2),encoding="utf-8")
                with (self.output/"dispatch-decisions.jsonl").open("a",encoding="utf-8") as log:
                    log.write(json.dumps(event)+"\n")
                return event
            return None
        handoff = set(jobs)
        self.used = True
        event = dict(seconds=elapsed,helper=helper,peer=peer,cells=jobs,route=escort,peer_route=peer_route,
                     message_id=message["id"],message_received=message["at"],
                     estimated_gain=gain,mode=self.mode)
        if self.mode=="gain":
            event.update(decision="assist",estimated_without=old_time,estimated_with=revised)
        for candidate in candidates:
            candidate["selected"] = (candidate["helper"]==helper and candidate["peer"]==peer
                                     and candidate["count"]==len(jobs) and candidate["feasible"])
        event["candidates"] = candidates
        (self.output/"assist.json").write_text(json.dumps(event,indent=2),encoding="utf-8")
        return helper,peer,handoff,escort,peer_route,event
