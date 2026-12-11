"""A tiny deterministic discrete-event simulator.

Processes are generators that yield commands:
  ("wait", seconds)        resume after a delay
  ("acquire", resource)    resume when a capacity slot is free (FIFO)
  ("release", resource)    free a slot
  ("all", [generators])    run sub-processes concurrently; resume with their return values
Time is simulated, so results are exact and reproducible; nothing sleeps.
"""

from __future__ import annotations

import heapq
from collections import deque
from collections.abc import Callable, Generator
from typing import Any

Proc = Generator[tuple, Any, Any]


class Sim:
    def __init__(self) -> None:
        self.now = 0.0
        self._queue: list[tuple[float, int, Callable[[], None]]] = []
        self._seq = 0

    def at(self, t: float, fn: Callable[[], None]) -> None:
        heapq.heappush(self._queue, (t, self._seq, fn))
        self._seq += 1

    def start(
        self, gen: Proc, done: Callable[[Any], None] | None = None, delay: float = 0.0
    ) -> None:
        self.at(self.now + delay, lambda: _step(self, gen, None, done))

    def run(self) -> None:
        while self._queue:
            t, _, fn = heapq.heappop(self._queue)
            self.now = t
            fn()


class Resource:
    """A capacity-limited resource, e.g. concurrent model invocations allowed by a quota."""

    def __init__(self, sim: Sim, capacity: int) -> None:
        self.sim, self.capacity = sim, capacity
        self.busy = 0
        self.waiting: deque[Callable[[], None]] = deque()
        self.max_waiting = 0

    def request(self, resume: Callable[[], None]) -> None:
        if self.busy < self.capacity:
            self.busy += 1
            self.sim.at(self.sim.now, resume)
        else:
            self.waiting.append(resume)
            self.max_waiting = max(self.max_waiting, len(self.waiting))

    def release(self) -> None:
        if self.waiting:
            self.sim.at(self.sim.now, self.waiting.popleft())
        else:
            self.busy -= 1


def _step(sim: Sim, gen: Proc, value: Any, done: Callable[[Any], None] | None) -> None:
    try:
        cmd = gen.send(value)
    except StopIteration as stop:
        if done is not None:
            done(stop.value)
        return
    kind = cmd[0]
    if kind == "wait":
        sim.at(sim.now + max(0.0, cmd[1]), lambda: _step(sim, gen, None, done))
    elif kind == "acquire":
        cmd[1].request(lambda: _step(sim, gen, None, done))
    elif kind == "release":
        cmd[1].release()
        sim.at(sim.now, lambda: _step(sim, gen, None, done))
    elif kind == "all":
        subs = list(cmd[1])
        if not subs:
            sim.at(sim.now, lambda: _step(sim, gen, [], done))
            return
        results: list[Any] = [None] * len(subs)
        left = [len(subs)]

        def finisher(i: int) -> Callable[[Any], None]:
            def fin(v: Any) -> None:
                results[i] = v
                left[0] -= 1
                if left[0] == 0:
                    _step(sim, gen, results, done)

            return fin

        for i, sub in enumerate(subs):
            sim.start(sub, finisher(i))
    else:
        raise ValueError(f"unknown command {kind!r}")
