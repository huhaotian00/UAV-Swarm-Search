"""Select and plan rule-based coverage handoffs."""
import json
from functools import lru_cache

from detour import shortest

SLOW_SPEED = .25
NORMAL_SPEED = .68
MAX_TRANSFER_CELLS = 10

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
    def __init__(self, radio, output):
        self.radio = radio
        self.output = output
        self.used = False

    def choose(self, paths, indices, cells, seen, allowed, elapsed):
        if self.used:
            return None
        choices = []
        for helper,path in paths.items():
            if indices[helper]!=len(path):
                continue
            for peer,message in self.radio.received[helper].items():
                reported_remaining = message["total"]-message["covered"]
                if peer!="Drone2" or elapsed-message["sent"]>5 or reported_remaining<6:
                    continue
                pending = allowed[peer]-seen[peer]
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
                        peer_route = [cells[peer]]
                        for target in remaining[:-count]:
                            peer_route.extend(shortest(peer_route[-1],target,allowed[peer]-transfer))
                        helper_space = allowed[helper] | (allowed[peer]-set(peer_route))
                        escort = shortest_visit(cells[helper],jobs,helper_space)
                    except ValueError:
                        continue
                    old_time = max(len(remaining),len(paths[peer])-indices[peer])/SLOW_SPEED
                    revised = max((len(peer_route)-1)/SLOW_SPEED,(len(escort)-1)/NORMAL_SPEED)
                    gain = old_time-revised
                    choices.append((gain,helper,peer,jobs,escort,peer_route,message))
        if not choices:
            return None
        gain,helper,peer,jobs,escort,peer_route,message = min(choices,key=lambda item:(-len(item[3]),len(item[4])))
        handoff = set(jobs)
        self.used = True
        event = dict(seconds=elapsed,helper=helper,peer=peer,cells=jobs,route=escort,peer_route=peer_route,
                     message_id=message["id"],message_received=message["at"],
                     estimated_gain=gain,mode="rule")
        (self.output/"assist.json").write_text(json.dumps(event,indent=2),encoding="utf-8")
        return helper,peer,handoff,escort,peer_route,event
