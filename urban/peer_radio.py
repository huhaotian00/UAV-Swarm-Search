"""Simulated peer progress broadcasts, delivered on the flight clock."""
import heapq
import itertools
import json
import random


class PeerRadio:
    def __init__(self, peers, path, delay, loss, seed):
        self.peers = tuple(peers)
        self.path = path
        self.delay = delay
        self.loss = loss
        self.rng = random.Random(seed)
        self.sequences = itertools.count(1)
        self.next_send = dict.fromkeys(self.peers,0.)
        self.pending = []
        self.received = {peer:{} for peer in self.peers}

    def sample(self, sender, elapsed, covered, total):
        events = []
        while self.pending and self.pending[0][0]<=elapsed:
            _,_,packet = heapq.heappop(self.pending)
            inbox = self.received[packet["receiver"]]
            last = inbox.get(packet["sender"])
            status = "stale" if last and last["id"]>=packet["id"] else "delivered"
            delivery = dict(packet,status=status,at=elapsed)
            if status=="delivered":
                inbox[packet["sender"]] = delivery
            events.append(delivery)
        if elapsed>=self.next_send[sender]:
            self.next_send[sender] = elapsed+2.
            for receiver in self.peers:
                if receiver==sender:
                    continue
                packet = dict(id=next(self.sequences),sender=sender,receiver=receiver,
                              sent=elapsed,covered=covered,total=total)
                dropped = self.rng.random()<self.loss
                due = round(elapsed+self.rng.uniform(self.delay*.75,self.delay*1.25),3)
                events.append(dict(packet,status="dropped" if dropped else "sent",at=elapsed,
                                   due=None if dropped else due))
                if not dropped:
                    heapq.heappush(self.pending,(due,packet["id"],packet))
        if events:
            with self.path.open("a",encoding="utf-8") as log:
                log.writelines(json.dumps(event)+"\n" for event in events)
        return events
