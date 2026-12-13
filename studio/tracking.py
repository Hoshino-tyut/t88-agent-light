"""Session arbitration. Only anonymous display numbers leave the tracker."""

from collections import OrderedDict
from dataclasses import dataclass


@dataclass
class Live:
    number: int
    state: str
    order: int
    seen: float
    source: str
    turn: str


class Tracker:
    def __init__(self):
        self.live = {}
        self.serial = 0
        self.sequences = OrderedDict()
        self.closed = OrderedDict()

    @staticmethod
    def remember(cache, key, value):
        cache[key] = value
        cache.move_to_end(key)
        if len(cache) > 2048:
            cache.popitem(last=False)

    def update(self, agent, session, state, now, source, turn, seq):
        key = agent, session
        old = self.live.get(key)
        if turn and (key, turn) in self.closed:
            return False
        if seq is not None:
            stream = (key, "callback" if source == "cancelled" else source)
            if seq <= self.sequences.get(stream, -1):
                return False
            self.remember(self.sequences, stream, seq)
        if state == "idle":
            if old and old.turn and turn and old.turn != turn:
                return False
            ended = turn or (old.turn if old else "")
            if ended and source not in ("process", "timeout", "dismiss"):
                self.remember(self.closed, (key, ended), True)
            return self.live.pop(key, None) is not None
        if not old and len(self.live) >= 256:
            raise ValueError("活跃会话过多")
        changed_turn = old and turn and old.turn and old.turn != turn
        if changed_turn:
            self.remember(self.closed, (key, old.turn), True)
        if old and not changed_turn and old.state == state:
            old.turn = turn or old.turn
            old.seen = now
            return False
        self.serial += 1
        number = old.number if old else self.serial
        self.live[key] = Live(
            number, state, self.serial, now, source, turn or (old.turn if old else "")
        )
        return True

    def clear(self, agent):
        for key in list(self.live):
            if key[0] == agent:
                del self.live[key]

    def ranked(self):
        return sorted(
            self.live.items(),
            key=lambda pair: (pair[1].state == "await", pair[1].order),
            reverse=True,
        )

    def rows(self, now):
        return [
            dict(
                agent=key[0],
                number=s.number,
                state=s.state,
                source=s.source,
                age=max(0, int(now - s.seen)),
            )
            for key, s in self.ranked()
        ]
