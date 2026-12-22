"""brain.py: how hotel_v3.py decides who gets which room. Read it top to bottom: the big
picture first, the details last.

    1. THE PICTURE    State: every room and guest at one moment. The matrix (room x time slot)
                      shows what each room will be doing for the next few hours.
    2. THE QUESTION   Which guest gets which room, at what time, and who (if anyone) moves.
                      A guest may wait in the LOBBY while their room is cleaned, so a room does
                      not have to be ready when it is given; it has to be ready in time.
    3. THE SEARCH     Biased steps first: the learned bias orders the choices, so the first full
                      plan comes from one quick dive. Then backtracking (branch and bound) tries
                      the other orders and combinations, and iterative deepening allows 0, then
                      1, then 2 reshuffle moves of staying guests. The clock stops it in time.
    4. THE ADVERSARY  Chaos answers every good plan: a late step-free booking, a late family,
                      slow cleaning, a room breaking. Minimax with alpha-beta pruning keeps the
                      plan whose worst case is best, and skips plans that can't beat it.
    5. THE BIAS       The weights that order the choices. chaos.py trains them on synthetic
                      chaos days and saves them in bias.json.

Everything here is plain Python and works on a State, so the same brain runs the real hotel
(hotel_v3.py) and the synthetic chaos days (chaos.py).
"""

import json
import os
import time
from dataclasses import dataclass, field

HERE = os.path.dirname(os.path.abspath(__file__))
BIAS_FILE = os.path.join(HERE, "bias.json")

INF = 10 ** 9
SLOT = 15             # minutes per column of the matrix
CLEAN_MIN = 30        # a cleaning takes about 30 hotel minutes
LOBBY_MAX = 30        # an arrived guest waits at most this long in the lobby
LOBBY_PLAN = 20       # the plan allows at most this long, as a safety margin
LOOKAHEAD = 90        # plan for guests arriving within this many minutes
COMMIT = 45           # give the room through the API this long before arrival
CHAOS_WEIGHT = 0.25   # how much the worst case counts next to the plan's own cost
TIE_SHARE = 0.1       # equal worst cases: the plan that copes better with the other chaos wins
SLACK = 60            # the search keeps plans up to this much dearer than the best, for the adversary

# What every outcome costs. Lower is better. A lost guest outweighs everything else.
COST = {
    "lost": 1000,     # a guest with no room in time
    "stuck": 1500,    # a guest left in a closed room (the notice was 25 of the 100 points)
    "move": 60,       # moving a staying guest (also makes their old room dirty)
    "rehold": 8,      # changing the room promised to a guest who has not arrived
    "wait": 2,        # per minute a guest waits in the lobby
    "waste": 15,      # per size the room is bigger than needed
    "floor1": 4,      # a floor-1 room for a guest who doesn't need floor 1
}

# The bias: weights of the features that order the choices (lower score is tried first).
FEATURES = ["waste", "wait", "needs_cleaner", "scarcity", "floor1_spare", "wish", "keep"]
DEFAULT_WEIGHTS = {"waste": 3.0, "wait": 1.0, "needs_cleaner": 0.5, "scarcity": 2.0,
                   "floor1_spare": 1.0, "wish": 1.0, "keep": -3.0}


def load_weights():
    """The trained bias from bias.json, or the hand-set default."""
    try:
        with open(BIAS_FILE) as f:
            w = json.load(f)["weights"]
        return {k: float(w.get(k, DEFAULT_WEIGHTS[k])) for k in FEATURES}
    except (OSError, ValueError, KeyError):
        return dict(DEFAULT_WEIGHTS)


# ================================================================ 1. THE PICTURE

@dataclass
class Room:
    n: int
    size: int                       # 1 single, 2 double, 3 family
    floor: int
    clean: bool = True
    cleaning_until: int = None      # a cleaner is inside until this minute
    occupant: str = None            # guest staying in it now
    free_at: int = None             # the occupant checks out at this minute (if known)
    closed: bool = False
    dirty_since: int = None


@dataclass
class Guest:
    gid: str
    name: str
    size: int                       # smallest room size that suits them
    lo: int = 1                     # floors they accept
    hi: int = 4
    arrival: int = 0
    here: bool = False              # arrived (in a room, or waiting in the lobby)
    room: int = None                # room they hold now
    staying: bool = False           # in their room now
    wishes: dict = field(default_factory=dict)   # room -> cost change (negative is wanted)
    leave_by: int = None            # must leave their room by this minute (room closed)


@dataclass
class State:
    now: int
    rooms: dict                     # number -> Room
    guests: dict                    # id -> Guest
    cleaners: int = 2


def fits(g, r):
    """The hard rules: open, big enough, on a floor the guest accepts."""
    return not r.closed and r.size >= g.size and g.lo <= r.floor <= g.hi


def static_cost(g, r):
    """What a room costs a guest, apart from waiting and moving."""
    c = COST["waste"] * (r.size - g.size) + g.wishes.get(r.n, 0)
    if r.floor == 1 and g.hi > 1:
        c += COST["floor1"]                     # keep floor 1 for guests who need it
    return c


def cleaner_times(state):
    """When each cleaner is free: busy ones when their room is done, the rest now."""
    busy = sorted(r.cleaning_until for r in state.rooms.values() if r.cleaning_until)
    return tuple(sorted(busy[:state.cleaners] + [state.now] * max(0, state.cleaners - len(busy))))


def matrix(state, plan=None, slots=8):
    """The room x time matrix as text, one row per room, one column per 15 minutes:
        .  clean and free     W  being cleaned     D  dirty     X  closed
        O  a guest is in it   P  planned for an arriving guest (from that slot on)"""
    t0 = state.now - state.now % SLOT
    planned = {}
    if plan:
        for gid, (room, start, _) in plan.assign.items():
            planned[room] = start
    head = "      " + " ".join(f"{(t0 + i * SLOT) // 60:02d}:{(t0 + i * SLOT) % 60:02d}" for i in range(slots))
    rows = [head]
    for n in sorted(state.rooms):
        r, cells = state.rooms[n], []
        for i in range(slots):
            t = t0 + i * SLOT
            if r.closed:
                c = "X"
            elif r.occupant and (r.free_at is None or t < r.free_at):
                c = "O"
            elif r.occupant:
                c = "P" if n in planned and t >= planned[n] else "D"     # checked out: dirty until cleaned
            elif n in planned and t >= planned[n]:
                c = "P"
            elif r.cleaning_until and t < r.cleaning_until:
                c = "W"
            elif not r.clean and not r.cleaning_until:
                c = "D"
            else:
                c = "."
            cells.append(f"  {c}  ")
        rows.append(f"{n:>4}  " + " ".join(cells))
    return "\n".join(rows)


# ================================================================ 2. THE QUESTION

@dataclass
class Plan:
    assign: dict                    # guest -> (room, start minute, lobby wait)
    moves: list                     # (guest, from room, to room, ready minute)
    lost: list                      # guests the plan cannot place
    clean: list                     # (room, needed by): rooms the plan needs cleaned, in order
    cost: float
    robust: float = 0.0             # cost plus the weighted worst case from chaos
    worst: str = ""                 # the chaos that hurts this plan most
    stats: dict = field(default_factory=dict)


def who_needs_a_room(state):
    """The variables of the search, in three kinds:
        forced    staying guests whose room is closed or no longer fits: they must move
        movable   staying guests who could move to free their room for someone (swaps)
        pending   guests arriving soon, or waiting in the lobby"""
    forced, movable, pending = [], [], []
    for g in state.guests.values():
        if g.staying:
            r = state.rooms.get(g.room)
            if r is None or not fits(g, r):
                forced.append(g)
            else:
                movable.append(g)
        elif g.here or g.arrival <= state.now + LOOKAHEAD:
            pending.append(g)
    return forced, movable, pending


# ================================================================ 3. THE SEARCH

def plan(state, weights=None, time_limit=0.25, node_limit=300000, dive_only=False,
         adversary=True, damage=None, keep=6):
    """The best plan within the budget. dive_only: the first, biased plan only (no search)."""
    weights = weights or DEFAULT_WEIGHTS
    t_start = time.monotonic()
    deadline = t_start + time_limit
    forced, movable, pending = who_needs_a_room(state)
    rooms = state.rooms
    now = state.now

    # Which staying guests are worth trying to move: only those in a room that a forced or
    # pending guest could use. The rest never move, so they are not part of the search.
    wanted = {n for g in forced + pending for n, r in rooms.items() if r.occupant and fits(g, r)}
    movable = [g for g in movable if g.room in wanted]

    # Scarcity: how many forced or pending guests each room fits. A scarce room is saved.
    fit_rooms = {g.gid: [n for n, r in rooms.items() if fits(g, r)] for g in forced + movable + pending}
    scarcity = {n: sum(n in fit_rooms[g.gid] for g in forced + pending) for n in rooms}

    # Variable order: forced first (deadlines), then staying guests who might move (a move must
    # come before the guest who takes the freed room), then pending, fewest options first.
    pending.sort(key=lambda g: (len(fit_rooms[g.gid]), not g.here, g.arrival, g.gid))
    forced.sort(key=lambda g: (g.leave_by or now, len(fit_rooms[g.gid])))
    order = [("forced", g) for g in forced] + [("movable", g) for g in movable] + [("pending", g) for g in pending]

    # Lower bound per variable: its cheapest possible outcome (for pruning).
    def least(kind, g):
        costs = [static_cost(g, rooms[n]) for n in fit_rooms[g.gid]]
        if kind == "movable":
            return 0
        if kind == "forced":
            return COST["move"] + min(costs) if costs else COST["stuck"]
        return min(min(costs), 0) if costs else COST["lost"]
    tail = [0] * (len(order) + 1)
    for i in range(len(order) - 1, -1, -1):
        tail[i] = tail[i + 1] + least(*order[i])

    # Rooms nobody in the search can take: staying guests who are not variables.
    in_search = {g.gid for _, g in order}
    blocked = {n for n, r in rooms.items() if r.occupant and r.occupant not in in_search and r.free_at is None}

    best = {"cost": INF}
    leaves = []                     # the best few full plans, for the adversary
    stats = {"nodes": 0, "deepest_moves": 0, "finished": True}

    def ready_time(n, vacated, cleaners):
        """When room n can take a guest, and the cleaner times after that. A dirty room takes
        the next free cleaner; a room vacated by a move becomes dirty when it is vacated."""
        r = rooms[n]
        if n in vacated:
            start = vacated[n]
        elif r.occupant:
            if r.free_at is None:
                return INF, cleaners
            start = r.free_at
        elif r.cleaning_until:
            return r.cleaning_until, cleaners
        elif r.clean:
            return now, cleaners
        else:
            start = now
        first = min(cleaners)
        finish = max(first, start) + CLEAN_MIN
        rest = list(cleaners)
        rest.remove(first)
        return finish, tuple(sorted(rest + [finish]))

    def options(kind, g, used, vacated, cleaners, moves_left):
        """Every choice for this variable at this node, biased order (best guess first).
        Each choice: (cost, room or None, start, wait, cleaners after, room vacated or None)."""
        out = []
        if kind == "movable":
            out.append((0, g.room, now, 0, cleaners, None, -INF))     # staying put is tried first
            if moves_left <= 0:
                return out
        for n in fit_rooms[g.gid]:
            if n in used or n in blocked:
                continue
            r = rooms[n]
            if kind in ("forced", "movable") and n == g.room:
                continue
            if r.occupant and r.occupant != g.gid and n not in vacated and r.free_at is None:
                continue
            ready, after = ready_time(n, vacated, cleaners)
            if kind == "movable":
                if ready > now:
                    continue                    # a guest is only moved into a room ready now
                start, wait = now, 0
                cost = COST["move"] + static_cost(g, r)
            elif kind == "forced":
                limit = g.leave_by if g.leave_by else now + LOBBY_PLAN
                if ready > max(limit, now):
                    continue
                start, wait = ready, 0
                cost = COST["move"] + static_cost(g, r) + COST["wait"] * max(0, ready - now) // 2
            else:
                start = max(ready, g.arrival if not g.here else now)
                wait = start - g.arrival
                limit = LOBBY_MAX - 2 if g.here else LOBBY_PLAN
                if wait > limit:
                    continue
                cost = static_cost(g, r) + COST["wait"] * max(0, wait)
                if g.room is not None and n != g.room:
                    cost += COST["rehold"]
            needs_cleaner = after != cleaners
            f = {"waste": r.size - g.size, "wait": max(0, wait) / 10, "needs_cleaner": float(needs_cleaner),
                 "scarcity": scarcity[n], "floor1_spare": float(r.floor == 1 and g.hi > 1),
                 "wish": g.wishes.get(n, 0) / 10, "keep": float(n == g.room)}
            bias = sum(weights[k] * f[k] for k in FEATURES)
            out.append((cost, n, start, wait, after, g.room if kind != "pending" else None, bias))
        out.sort(key=lambda o: (o[6], o[0], o[1] or 0))
        miss = COST["stuck"] if kind == "forced" else COST["lost"] if kind == "pending" else 0
        if kind != "movable":
            out.append((miss, None, None, None, cleaners, None, INF))  # no room: always the last choice
        return out

    def leaf(cost, chosen, moves, cleaners, cleaned):
        p = (cost, dict(chosen), list(moves), cleaners, list(cleaned))
        leaves.append(p)
        leaves.sort(key=lambda x: x[0])
        del leaves[keep:]
        if cost < best["cost"]:
            best["cost"] = cost

    def search(i, cost, used, vacated, cleaners, chosen, moves, cleaned, moves_left, budget):
        stats["nodes"] += 1
        bound = best["cost"] + (SLACK if not dive_only else 0)
        if len(leaves) >= keep:
            bound = min(bound, leaves[-1][0])
        if leaves and cost + tail[i] >= bound:
            return                              # can't get near the best plans found: cut
        if leaves and (stats["nodes"] > budget or time.monotonic() > deadline):
            stats["finished"] = False
            return
        if i == len(order):
            leaf(cost, chosen, moves, cleaners, cleaned)
            return
        kind, g = order[i]
        for c, n, start, wait, after, frm, _ in options(kind, g, used, vacated, cleaners, moves_left):
            chosen[g.gid] = (n, start, wait)
            moved = kind != "pending" and n is not None and n != g.room
            new_vacated = vacated
            if moved:
                moves.append((g.gid, g.room, n, start))
                new_vacated = {**vacated, g.room: max(now, start)}
            if after != cleaners and n is not None:
                cleaned.append((n, start))
            search(i + 1, cost + c, used | ({n} if n is not None else set()), new_vacated, after,
                   chosen, moves, cleaned, moves_left - moved, budget)
            if after != cleaners and n is not None:
                cleaned.pop()
            if moved:
                moves.pop()
            del chosen[g.gid]
            if dive_only and leaves:
                return                          # the first, biased plan only

    start_used = frozenset()
    base = cleaner_times(state)
    if dive_only:
        search(0, 0, start_used, {}, base, {}, [], [], 0, len(order) + 1)
    else:
        # Iterative deepening on reshuffles: no moves first, then 1, then 2. Each round may
        # find a cheaper plan; the clock stops the deepening when time runs out.
        for depth in (0, 1, 2):
            if depth > 0 and not movable:
                break
            budget = stats["nodes"] + node_limit // 3
            search(0, 0, start_used, {}, base, {}, [], [], depth, budget)
            stats["deepest_moves"] = depth
            if time.monotonic() > deadline:
                stats["finished"] = False
                break
    stats["search_s"] = round(time.monotonic() - t_start, 3)

    plans = [make_plan(state, order, p) for p in leaves]
    if not plans:
        return Plan({}, [], [g.gid for _, g in order if _ == "pending"], [], INF, INF, "", stats)
    if adversary and not dive_only:
        chosen = choose_against_chaos(state, plans, damage, stats)
    else:
        chosen = plans[0]
        chosen.robust = chosen.cost
    chosen.stats = stats
    return chosen


def make_plan(state, order, leaf):
    cost, chosen, moves, cleaners, cleaned = leaf
    assign, lost = {}, []
    kinds = {g.gid: kind for kind, g in order}
    for gid, (n, start, wait) in chosen.items():
        if kinds[gid] == "pending":
            if n is None:
                lost.append(gid)
            else:
                assign[gid] = (n, start, wait)
    stuck = [gid for gid, (n, _, _) in chosen.items() if kinds[gid] == "forced" and n is None]
    # Rooms to clean, by when they are needed: a moved guest's old room too (for whoever takes it).
    need = sorted(cleaned, key=lambda x: x[1])
    p = Plan(assign, moves, lost, need, cost)
    p.stuck = stuck
    p.cleaners_after = cleaners
    return p


def root_choices(state, g):
    """The rooms a pending guest could take right now, each with the features the bias weighs.
    Used to train the bias: which of these did the full search pick?"""
    _, _, pending = who_needs_a_room(state)
    scarcity = {n: sum(fits(o, r) for o in pending) for n, r in state.rooms.items()}
    cleaners = cleaner_times(state)
    out = []
    for n, r in state.rooms.items():
        if not fits(g, r) or (r.occupant and r.occupant != g.gid):
            continue
        if r.clean and not r.cleaning_until:
            ready, needs_cleaner = state.now, 0.0
        elif r.cleaning_until:
            ready, needs_cleaner = r.cleaning_until, 0.0
        else:
            ready, needs_cleaner = max(min(cleaners), state.now) + CLEAN_MIN, 1.0
        wait = max(ready, g.arrival if not g.here else state.now) - g.arrival
        if wait > (LOBBY_MAX - 2 if g.here else LOBBY_PLAN):
            continue
        out.append((n, {"waste": r.size - g.size, "wait": max(0, wait) / 10, "needs_cleaner": needs_cleaner,
                        "scarcity": scarcity[n] - 1, "floor1_spare": float(r.floor == 1 and g.hi > 1),
                        "wish": g.wishes.get(n, 0) / 10, "keep": float(n == g.room)}))
    return out


# ================================================================ 4. THE ADVERSARY

def disturbances(state):
    """What chaos can do next. Each is answered by a quick, greedy reply."""
    now = state.now
    return [
        ("late step-free booking", {"guest": Guest("chaos-sf", "late step-free guest", 2, 1, 1, now + 60)}),
        ("late family booking", {"guest": Guest("chaos-fam", "late family", 3, 1, 4, now + 60)}),
        ("slow cleaning", {"delay": 20}),
        ("a planned room breaks", {"break": True}),
    ]


def reply_cost(state, p, guest):
    """Chaos added a guest: the cheapest room left for them (lobby allowed), or lost."""
    used = {room for room, _, _ in p.assign.values()} | {to for _, _, to, _ in p.moves}
    used |= {r.n for r in state.rooms.values() if r.occupant}
    cleaners = getattr(p, "cleaners_after", cleaner_times(state))
    best = COST["lost"]
    for n, r in state.rooms.items():
        if n in used or not fits(guest, r):
            continue
        if r.clean and not r.cleaning_until:
            ready = state.now
        elif r.cleaning_until:
            ready = r.cleaning_until
        else:
            ready = max(min(cleaners), state.now) + CLEAN_MIN
        wait = max(0, ready - guest.arrival)
        if wait <= LOBBY_PLAN:
            best = min(best, static_cost(guest, r) + COST["wait"] * wait)
    return best


def damage_of(state, p, name, what):
    """How much worse the plan gets when chaos does this, after our best quick reply."""
    if "guest" in what:
        return reply_cost(state, p, what["guest"])
    if "delay" in what:                         # every cleaning takes longer
        extra = 0
        for gid, (n, start, wait) in p.assign.items():
            r = state.rooms[n]
            if not (r.clean and not r.cleaning_until):
                g = state.guests[gid]
                new_wait = max(0, start + what["delay"] - g.arrival)
                extra += COST["lost"] if new_wait > LOBBY_MAX else COST["wait"] * (new_wait - max(0, wait))
        return extra
    if "break" in what and p.assign:            # the first planned room breaks: its guest needs another
        gid, (n, _, _) = min(p.assign.items(), key=lambda kv: kv[1][1])
        g = state.guests[gid]
        return reply_cost(state, p, Guest(gid, g.name, g.size, g.lo, g.hi, g.arrival, wishes=g.wishes))
    return 0


def choose_against_chaos(state, plans, damage, stats):
    """Minimax with alpha-beta pruning, two plies: we pick a plan (minimizing), chaos picks the
    disturbance that hurts it most (maximizing). Plans are tried cheapest first and chaos's
    moves most damaging first (the bias: last time's damage), so the cuts come early:
        - a plan whose own cost already can't beat the best guaranteed value: stop (all the
          later plans cost even more)
        - inside a plan, as soon as one disturbance pushes it past that value: cut, the rest
          of chaos's moves for this plan don't need checking"""
    damage = damage if damage is not None else {}
    moves = sorted(disturbances(state), key=lambda d: -damage.get(d[0], 0))
    alpha, best = INF, plans[0]
    # A plan's value: its cost + CHAOS_WEIGHT x (worst damage + TIE_SHARE x total damage).
    stats["chaos_checks"] = stats["chaos_cuts"] = stats["plans_cut"] = 0
    for i, p in enumerate(plans):
        if p.cost >= alpha:
            stats["plans_cut"] += len(plans) - i
            break
        worst, total, worst_name = 0, 0, ""
        for name, what in moves:
            stats["chaos_checks"] += 1
            d = damage_of(state, p, name, what)
            damage[name] = max(d, damage.get(name, 0) * 0.9)
            total += d
            if d > worst:
                worst, worst_name = d, name
            # The value only grows as chaos tries more moves, so it is safe to cut here.
            if p.cost + CHAOS_WEIGHT * (worst + TIE_SHARE * total) >= alpha:
                stats["chaos_cuts"] += 1
                break                           # beta cut: this plan can't beat the best
        value = p.cost + CHAOS_WEIGHT * (worst + TIE_SHARE * total)
        p.robust, p.worst = value, worst_name
        if value < alpha:
            alpha, best = value, p
    return best


# ================================================================ 5. TURNING A PLAN INTO ACTIONS

def actions(state, p, dirty_rooms):
    """What to do right now, in this order:
        1. moves whose target room is ready (forced moves first: they were planned first)
        2. rooms for guests arriving within COMMIT minutes or waiting in the lobby; the room may
           still be being cleaned: the guest waits in the lobby until it is clean
        3. free cleaners to the rooms the plan needs, earliest first, then the longest dirty"""
    out = []
    moved_out = set()
    for gid, frm, to, ready in p.moves:
        r = state.rooms[to]
        if ready <= state.now and r.clean and not r.cleaning_until and not r.occupant:
            out.append(("move", gid, to))
            moved_out.add(frm)
    for gid, (n, start, wait) in sorted(p.assign.items(), key=lambda kv: kv[1][1]):
        g = state.guests[gid]
        r = state.rooms[n]
        if g.room == n or not (g.here or g.arrival <= state.now + COMMIT):
            continue
        if r.occupant and r.occupant != gid and n not in moved_out:
            continue                            # its guest has not moved out yet
        out.append(("assign", gid, n))
    busy = sum(1 for r in state.rooms.values() if r.cleaning_until)
    free = state.cleaners - busy
    if free > 0:
        planned = [n for n, _ in p.clean if n in dirty_rooms]
        rest = sorted((n for n in dirty_rooms if n not in planned and not state.rooms[n].closed),
                      key=lambda n: (state.rooms[n].dirty_since or state.now, n))
        for n in (planned + rest)[:free]:
            out.append(("clean", None, n))
    return out
