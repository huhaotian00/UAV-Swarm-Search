"""Coverage-aware route shortening inside a fixed, obstacle-free cell set."""
from collections import deque


def coverage_route(original, current, visited, priority=(), first_phase_space=None):
    original = list(map(tuple, original))
    allowed = set(original)
    current = tuple(current)
    visited = set(map(tuple, visited))
    pending = allowed - visited
    priority = set(map(tuple, priority)) & pending
    rank = {cell: i for i, cell in reversed(list(enumerate(original)))}
    graphs = {}

    def leg(start, end, space):
        key = (start, frozenset(space))
        if key not in graphs:
            parents = {start: None}
            queue = deque([start])
            while queue:
                r, c = queue.popleft()
                for n in ((r-1,c),(r,c-1),(r,c+1),(r+1,c)):
                    if n in space and n not in parents:
                        parents[n] = (r,c)
                        queue.append(n)
            graphs[key] = parents
        parents = graphs[key]
        if end not in parents:
            raise ValueError("Coverage phase is disconnected")
        result = []
        while end != start:
            result.append(end)
            end = parents[end]
        return result[::-1]

    def score(path):
        directions = [(b[0]-a[0],b[1]-a[1]) for a,b in zip(path,path[1:])]
        return len(path), sum(a!=b for a,b in zip(directions,directions[1:])), path

    def shorten(path, targets, space):
        # Remove only detours whose required coverage is retained by the shortcut.
        while True:
            best = path
            prefix = [set()]
            for c in path:
                prefix.append(prefix[-1] | {c})
            suffix = [set() for _ in range(len(path)+1)]
            for i in range(len(path)-1,-1,-1):
                suffix[i] = suffix[i+1] | {path[i]}
            for i, start in enumerate(path):
                if targets <= prefix[i+1] and len(best)>i+1:
                    best = path[:i+1]
                for j in range(i+2,len(path)):
                    bridge = leg(start,path[j],space)
                    if len(bridge)<j-i and targets <= prefix[i+1] | set(bridge) | suffix[j+1]:
                        option = path[:i+1]+bridge+path[j+1:]
                        if score(option)<score(best):
                            best=option
            if len(best)==len(path):
                return best
            path=best

    def alternatives(start, targets, space):
        if not targets:
            return [[start]]
        options = []
        # Compare the original order, both sweep axes/directions and nearest walks.
        for strategy in range(13):
            todo = set(targets)
            path = [start]
            todo.discard(start)
            while todo:
                if strategy==0:
                    goal=min(todo,key=lambda c:rank[c])
                elif strategy<=8:
                    axis=(strategy-1)//4
                    reverse_line=bool((strategy-1)%4//2)
                    reverse_first=bool((strategy-1)%2)
                    lines=sorted({c[axis] for c in todo},reverse=reverse_line)
                    line=lines[0]
                    # Fixed line parity avoids changing the sweep after partial visits.
                    parity=sorted({c[axis] for c in targets},reverse=reverse_line).index(line)
                    goal=sorted((c for c in todo if c[axis]==line),reverse=bool(parity%2)^reverse_first)[0]
                else:
                    def key(c):
                        degree=sum(n in todo for n in ((c[0]-1,c[1]),(c[0]+1,c[1]),(c[0],c[1]-1),(c[0],c[1]+1)))
                        tie=(degree,rank[c]) if strategy==9 else (-degree,rank[c]) if strategy==10 else (c if strategy==11 else (-c[0],-c[1]))
                        return len(leg(path[-1],c,space)),tie
                    goal=min(todo,key=key)
                segment=leg(path[-1],goal,space)
                path.extend(segment)
                todo.difference_update(segment)
            options.append(shorten(path,targets,space))
        return sorted({tuple(p) for p in options},key=score)

    candidates = [[current]]
    phases = [priority, pending-priority] if priority else [pending]
    for index, targets in enumerate(phases):
        space = set(first_phase_space) if index==0 and priority and first_phase_space is not None else allowed
        following = []
        for prefix in candidates:
            goals=targets-set(prefix)
            for tail in alternatives(prefix[-1],goals,space):
                following.append(prefix+list(tail)[1:])
        # Keep alternatives with different endpoints as the next phase cost differs.
        best_by_end={}
        for path in sorted(following,key=score):
            best_by_end.setdefault(path[-1],path)
        candidates=list(best_by_end.values())[:16]
    result=min(candidates,key=score)
    assert result[0]==current and pending<=set(result) and set(result)<=allowed
    assert all(abs(a[0]-b[0])+abs(a[1]-b[1])==1 for a,b in zip(result,result[1:]))
    return result
