"""The lane scheduler: a plain function over leaf data (#9).

An item is {key, hours, preds, eff_priority, wbs_index}. plan() is a
non-preemptive list schedule: the first lane to come free takes the ready
item with the most urgent effective priority, then the lowest wbs_index,
then the earliest in the input. pick_ready() is that ordering rule on its own.
This module imports nothing from gantry, and the week planner
(gantry/planner.py, #61) picks its leaves through pick_ready(), so it extends
the rule rather than forking it.

gantry/static/schedule.js is the page's copy. Its plan, pickReady and limit
are line-for-line twins of plan(), pick_ready() and limit(); its chainHours
gives chain_hours()'s hours without the chain's keys. work_order() and
heaviest() have no copy there, because only the build uses them (#77's paths,
gantry/path.py). tests/test_schedule_agreement.py holds the two files to the
same results.

Plain loops and no recursion: Python's float sum is compensated and the page
script's is not, and a WBS can hold chains deeper than the recursion limit.
"""

import heapq
import math

_CYCLE = "plan: no item can start; the waits hold a cycle"


def _check(items):
    keys = set()
    for item in items:
        if item["key"] in keys:
            raise ValueError(f"plan: duplicate key {item['key']!r}")
        keys.add(item["key"])
    for item in items:
        for pred in item["preds"]:
            if pred not in keys:
                raise ValueError(f"plan: {item['key']!r} waits on {pred!r}, which is not an item")
        hours = item["hours"]
        if isinstance(hours, bool) or not isinstance(hours, (int, float)) or not math.isfinite(hours) or hours <= 0:
            raise ValueError(f"plan: {item['key']!r} has hours {hours!r}; hours must be a finite number above 0")


def pick_ready(ready) -> dict:
    """The item of a non-empty `ready` with the lowest (eff_priority, wbs_index);
    on a full tie the earliest in `ready`."""
    pick = ready[0]
    for item in ready[1:]:
        if (item["eff_priority"], item["wbs_index"]) < (pick["eff_priority"], pick["wbs_index"]):
            pick = item
    return pick


def work_order(items) -> list[str]:
    """The keys of `items` in one-lane work order: plan(items, 1), by start.

    With one lane every placed item has ended when the lane comes free, so
    plan's ready set is the items whose preds are all placed, and its pick is
    pick_ready's (eff_priority, wbs_index, input position). A heap keyed so
    gives the same order without plan's scan of every pending item per pick (a
    test holds the two equal). Refuses the items plan refuses."""
    _check(items)
    waiting = {item["key"]: len(item["preds"]) for item in items}
    succ = {item["key"]: [] for item in items}
    for item in items:
        for pred in item["preds"]:
            succ[pred].append(item["key"])
    entry = {item["key"]: (item["eff_priority"], item["wbs_index"], i) for i, item in enumerate(items)}
    ready = [entry[k] + (k,) for k, n in waiting.items() if n == 0]
    heapq.heapify(ready)
    order = []
    while ready:
        key = heapq.heappop(ready)[-1]
        order.append(key)
        for s in succ[key]:
            waiting[s] -= 1
            if waiting[s] == 0:
                heapq.heappush(ready, entry[s] + (s,))
    if len(order) < len(items):
        raise ValueError(_CYCLE)
    return order


def plan(items, lanes) -> dict[str, tuple[float, float, int]]:
    """{key: (start, end, lane)}, hours from 0.0; ValueError on bad input or a cycle."""
    if isinstance(lanes, bool) or not isinstance(lanes, int) or lanes < 1:
        raise ValueError("plan: lanes must be a whole number from 1")
    _check(items)
    free = [0.0] * lanes
    out = {}
    pending = list(items)
    while pending:
        li = 0
        for i in range(1, lanes):
            if free[i] < free[li]:
                li = i
        now = free[li]
        ready = [item for item in pending if all(p in out and out[p][1] <= now for p in item["preds"])]
        if not ready:
            later = [end for _, end, _ in out.values() if end > now]
            if not later:
                raise ValueError(_CYCLE)
            free[li] = min(later)
            continue
        pick = pick_ready(ready)
        end = now + pick["hours"]
        out[pick["key"]] = (now, end, li)
        free[li] = end
        pending.remove(pick)
    return out


def _earlier(a, b, rank):
    """Whether item `a` wins a tie over `b`: the lower wbs_index, then the earlier item."""
    return (a["wbs_index"], rank[a["key"]]) < (b["wbs_index"], rank[b["key"]])


def heaviest(items) -> tuple[tuple[str, ...], float]:
    """(keys first to last, hours) of the heaviest chain of waits over every
    item, unlinked ones included. A tie, among a leaf's predecessors or among
    chain ends, goes to the lower wbs_index, then to the earlier item. Refuses
    the items plan refuses."""
    _check(items)
    if not items:
        return (), 0.0
    by_key = {item["key"]: item for item in items}
    rank = {item["key"]: i for i, item in enumerate(items)}
    succ = {item["key"]: [] for item in items}
    indeg = {item["key"]: len(item["preds"]) for item in items}
    for item in items:
        for pred in item["preds"]:
            succ[pred].append(item["key"])
    queue = [item["key"] for item in items if indeg[item["key"]] == 0]
    best, back = {}, {}
    head = 0
    while head < len(queue):
        key = queue[head]
        head += 1
        before, via = 0.0, None
        for pred in by_key[key]["preds"]:
            if via is None or best[pred] > before or (best[pred] == before
                                                       and _earlier(by_key[pred], by_key[via], rank)):
                before, via = max(before, best[pred]), pred
        best[key] = before + by_key[key]["hours"]
        back[key] = via
        for s in succ[key]:
            indeg[s] -= 1
            if indeg[s] == 0:
                queue.append(s)
    if len(queue) < len(items):
        raise ValueError(_CYCLE)
    end = None
    for item in items:
        k = item["key"]
        if end is None or best[k] > best[end] or (best[k] == best[end] and _earlier(item, by_key[end], rank)):
            end = k
    chain = []
    k = end
    while k is not None:
        chain.append(k)
        k = back[k]
    chain.reverse()
    return tuple(chain), best[end]


def chain_hours(items) -> float:
    """The hours of the heaviest chain of waits, over every item."""
    return heaviest(items)[1]


def limit(items, lanes) -> str:
    """"chain" when the plan ends with the heaviest chain, else "capacity"."""
    p = plan(items, lanes)
    end = max((e for _, e, _ in p.values()), default=0.0)
    return "chain" if end <= chain_hours(items) else "capacity"
