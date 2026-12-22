"""chaos.py: synthetic chaos days, a fast hotel simulator, and training of the brain's bias.

    python3 chaos.py imitate      train the bias to imitate the full search (the method kept), save bias.json
    python3 chaos.py train        the first method tried: evolution strategy on day scores (too noisy)
    python3 chaos.py test         compare default bias, trained bias, and full search on new days

Big picture first:
    1. MAKE A DAY      random rooms, staying guests, arrivals with random needs, late bookings,
                       cancellations, room closures with short warning, cleanings that run slow
    2. PLAY THE DAY    every 5 hotel minutes: build the State, ask brain.plan, carry out
                       brain.actions, exactly like hotel_v3.py does against the real hotel.
                       Guests wait in the lobby up to 30 minutes, then leave.
    3. SCORE THE DAY   lost guests, guests left in closed rooms, moves, lobby minutes, wasted space
    4. TRAIN THE BIAS  the bias orders the search's choices. Trained with a simple evolution
                       strategy: try small random changes to the weights, keep a change only if
                       the biased plan (the first dive, no search) does better on the same days.
                       Then the full search starts from better first guesses.

The simulator follows the fake hotel's rules (fake_hotel.py): cleaning about 30 minutes, two
cleaners, a moved guest's old room becomes dirty, a guest checks in once their room is clean.
"""

import json
import random
import sys
import time

import brain
from brain import Room, Guest, State

SIZE_OF = {1: 1, 2: 1, 3: 2, 4: 2, 5: 3}
START, END, DT = 6 * 60, 12 * 60, 5
SCORE = {"lost": 100, "stuck": 150, "moves": 10, "wait": 0.5, "waste": 2}


# ================================================================ 1. MAKE A DAY

def make_day(seed):
    """One random day of chaos, as plain data."""
    rnd = random.Random(seed)
    rooms = {f * 100 + i: {"size": SIZE_OF[i], "clean": True, "occupant": None}
             for f in range(1, 5) for i in range(1, 6)}
    guests, events = {}, []
    for n in rnd.sample(sorted(rooms), rnd.randint(5, 9)):          # guests staying from last night
        gid = f"S{n}"
        out = rnd.choice([None, None] + list(range(390, 660, 15)))
        guests[gid] = {"size": rooms[n]["size"], "lo": 1, "hi": 4, "arrival": START, "room": n,
                       "staying": True, "here": True, "known": START, "out": out, "wishes": {}}
        rooms[n]["occupant"] = gid
    for n in rnd.sample([n for n in rooms if not rooms[n]["occupant"]], 3):
        rooms[n]["clean"] = False
    for k in range(rnd.randint(11, 18)):                             # arrivals
        gid = f"B{k}"
        size = rnd.choices([1, 2, 3], [0.4, 0.35, 0.25])[0]
        lo, hi = 1, 4
        r = rnd.random()
        if r < 0.15:
            hi = 1                                                  # step-free
        elif r < 0.25:
            hi = 2                                                  # afraid of heights / child and lift
        elif r < 0.33:
            lo = 3                                                  # quiet, high floor
        arrival = rnd.randrange(420, 700, 5)
        late = rnd.random() < 0.25                                  # booked at short notice
        known = max(START, arrival - rnd.randint(30, 75)) if late else START
        wishes = {}
        if rnd.random() < 0.1:
            wishes[rnd.choice(sorted(rooms))] = -20                 # "same room as last time"
        guests[gid] = {"size": size, "lo": lo, "hi": hi, "arrival": arrival, "room": None,
                       "staying": False, "here": False, "known": known, "out": None, "wishes": wishes}
        if rnd.random() < 0.08:
            events.append((rnd.randint(START, arrival - 10), "cancel", gid))
    if rnd.random() < 0.6:                                          # a notice closes rooms
        at = rnd.randrange(480, 640, 5)
        lead = rnd.choice([20, 30, 45])
        if rnd.random() < 0.5:
            closing = [rnd.randint(1, 4) * 100 + i for i in range(1, 6)]
        else:
            closing = rnd.sample(sorted(rooms), 2)
        until = None if rnd.random() < 0.6 else at + lead + 60
        events.append((at, "notice", (closing, at + lead, until)))
    slow = rnd.choice([0, 0, 5, 10, 20])                            # cleanings run slow today
    return {"rooms": rooms, "guests": guests, "events": sorted(events, key=lambda e: e[0]),
            "slow": slow, "seed": seed}


# ================================================================ 2. PLAY THE DAY

def play(day, weights, mode="dive", node_limit=3000, record=None):
    """Run one day with the brain. mode: 'dive' (the biased first plan only) or 'search'."""
    rnd = random.Random(day["seed"] + 1)
    rooms = {n: dict(r, cleaning_until=None, dirty_since=None if r["clean"] else START)
             for n, r in day["rooms"].items()}
    guests = {g: dict(v) for g, v in day["guests"].items()}
    events = list(day["events"])
    closed = {}                                                     # room -> (out by, open again)
    gone, lost, stuck, moves, waits, waste = set(), set(), set(), 0, 0, 0
    damage = {}
    for t in range(START, END, DT):
        # -- the world moves on
        while events and events[0][0] <= t:
            _, kind, what = events.pop(0)
            if kind == "cancel" and what not in gone:
                gone.add(what)
                g = guests[what]
                g["room"] = None
            elif kind == "notice":
                rooms_closed, out_by, until = what
                for n in rooms_closed:
                    closed[n] = (out_by, until)
        for n, (out_by, until) in list(closed.items()):
            if until is not None and t >= until:
                del closed[n]
        for n, r in rooms.items():
            if r["cleaning_until"] is not None and t >= r["cleaning_until"]:
                r.update(clean=True, cleaning_until=None, dirty_since=None)
        for gid, g in guests.items():
            if gid in gone:
                continue
            if g["staying"] and g["out"] is not None and t >= g["out"]:
                rooms[g["room"]].update(occupant=None, clean=False, dirty_since=t)
                gone.add(gid)
                continue
            if not g["staying"] and t >= g["arrival"]:
                g["here"] = True
                n = g["room"]
                if n is not None and rooms[n]["clean"] and rooms[n]["cleaning_until"] is None \
                        and rooms[n]["occupant"] in (None, gid):
                    g["staying"] = True
                    rooms[n]["occupant"] = gid
                    waits += max(0, t - g["arrival"])
                    waste += rooms[n]["size"] - g["size"]
                elif t >= g["arrival"] + brain.LOBBY_MAX:
                    lost.add(gid)
                    gone.add(gid)
            if g["staying"] and g["room"] in closed and t >= closed[g["room"]][0]:
                stuck.add(gid)

        # -- the brain looks and decides, exactly as hotel_v3 does
        state = State(now=t, rooms={}, guests={}, cleaners=2)
        for n, r in rooms.items():
            occ = r["occupant"]
            state.rooms[n] = Room(n=n, size=r["size"], floor=n // 100,
                                  clean=r["clean"] and r["cleaning_until"] is None,
                                  cleaning_until=r["cleaning_until"], occupant=occ,
                                  free_at=guests[occ]["out"] if occ and guests[occ]["out"] else None,
                                  closed=n in closed, dirty_since=r["dirty_since"])
        for gid, g in guests.items():
            if gid in gone or g["known"] > t:
                continue
            state.guests[gid] = Guest(gid=gid, name=gid, size=g["size"], lo=g["lo"], hi=g["hi"],
                                      arrival=g["arrival"], here=g["here"], room=g["room"],
                                      staying=g["staying"], wishes=g["wishes"],
                                      leave_by=closed[g["room"]][0] if g["staying"] and g["room"] in closed else None)
        p = brain.plan(state, weights, time_limit=10, node_limit=node_limit,
                       dive_only=(mode == "dive"), adversary=(mode == "search"), damage=damage)
        dirty = {n for n, r in rooms.items() if not r["clean"] and r["cleaning_until"] is None and not r["occupant"]}
        if record is not None:
            record.append((state, dict(p.assign)))

        # -- carry out the actions
        for kind, gid, n in brain.actions(state, p, dirty):
            if kind == "move":
                g = guests[gid]
                rooms[g["room"]].update(occupant=None, clean=False, dirty_since=t)
                rooms[n]["occupant"] = gid
                g["room"] = n
                moves += 1
            elif kind == "assign":
                guests[gid]["room"] = n
            elif kind == "clean":
                if sum(1 for r in rooms.values() if r["cleaning_until"] is not None) < 2:
                    rooms[n]["cleaning_until"] = t + brain.CLEAN_MIN + rnd.randint(0, day["slow"])
    lost |= {gid for gid, g in guests.items() if gid not in gone and not g["staying"] and g["here"]}
    return {"lost": len(lost), "stuck": len(stuck), "moves": moves, "wait": waits, "waste": waste}


# ================================================================ 3. SCORE THE DAY

def score(result):
    """Lower is better."""
    return sum(SCORE[k] * result[k] for k in SCORE)


def evaluate(weights, days, mode="dive"):
    results = [play(d, weights, mode) for d in days]
    total = {k: sum(r[k] for r in results) / len(results) for k in SCORE}
    return sum(score(r) for r in results) / len(results), total


# ================================================================ 4. TRAIN THE BIAS

def train(generations=40, children=6, n_days=30, seed=7):
    """(1+lambda) evolution strategy on the bias weights, judged on the biased dive alone.
    Every generation plays a FRESH batch of chaos days, parent and children on the same days,
    so a change survives only if it helps on days it has not seen (no fitting to one batch)."""
    rnd = random.Random(seed)
    best = dict(brain.DEFAULT_WEIGHTS)
    sigma = 1.0
    history = []
    for gen in range(generations):
        days = [make_day(100000 + gen * 1000 + i) for i in range(n_days)]
        parent, _ = evaluate(best, days)
        champion, champion_score = best, parent
        for _ in range(children):
            child = {k: round(v + rnd.gauss(0, sigma), 2) for k, v in best.items()}
            s, _ = evaluate(child, days)
            if s < champion_score - 0.5:            # must beat the parent clearly, on the same days
                champion, champion_score = child, s
        improved = champion is not best
        best = champion
        sigma = sigma * 1.2 if improved else max(0.15, sigma * 0.8)
        history.append({"parent": round(parent, 1), "best": round(champion_score, 1), "kept_change": improved})
        print(f"generation {gen + 1}: parent {parent:.1f} -> {champion_score:.1f}"
              + ("  (change kept)" if improved else ""), flush=True)
    return best, None, history


def imitate(n_days=60, epochs=30, seed=11):
    """Learn the bias from the search: for every guest the full search placed, the room it chose
    should get the lowest bias score among that guest's choices. Averaged perceptron, ranking form."""
    examples = []
    for i in range(n_days):
        rec = []
        play(make_day(200000 + i), brain.DEFAULT_WEIGHTS, mode="search", record=rec)
        for state, assign in rec:
            for gid, (room, _, _) in assign.items():
                choices = brain.root_choices(state, state.guests[gid])
                if len(choices) > 1 and any(n == room for n, _ in choices):
                    examples.append((room, choices))
    rnd = random.Random(seed)
    w = dict(brain.DEFAULT_WEIGHTS)
    total = {k: 0.0 for k in w}
    steps = 0
    for epoch in range(epochs):
        rnd.shuffle(examples)
        wrong = 0
        for room, choices in examples:
            score = lambda f: sum(w[k] * f[k] for k in brain.FEATURES)
            guess, f_guess = min(choices, key=lambda c: (score(c[1]), c[0]))
            if guess != room:
                wrong += 1
                f_right = next(f for n, f in choices if n == room)
                for k in w:                     # push the search's choice down, the wrong guess up
                    w[k] += 0.05 * (f_guess[k] - f_right[k])
            for k in w:
                total[k] += w[k]
            steps += 1
        print(f"epoch {epoch + 1}: the bias's first guess differs from the search on {wrong} of {len(examples)}", flush=True)
    return {k: round(total[k] / steps, 3) for k in w}, len(examples)


def agreement(weights, n_days=20):
    """How often the biased first guess picks the room the full search picks, on new days."""
    same = all_ = 0
    for i in range(n_days):
        rec = []
        play(make_day(300000 + i), brain.DEFAULT_WEIGHTS, mode="search", record=rec)
        for state, assign in rec:
            for gid, (room, _, _) in assign.items():
                choices = brain.root_choices(state, state.guests[gid])
                if len(choices) > 1 and any(n == room for n, _ in choices):
                    guess = min(choices, key=lambda c: (sum(weights[k] * c[1][k] for k in brain.FEATURES), c[0]))[0]
                    same += guess == room
                    all_ += 1
    return round(same / max(1, all_), 3)


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else "test"
    if what == "imitate":
        t = time.time()
        weights, n = imitate()
        test_days = [make_day(5000 + i) for i in range(60)]
        d_score, d_parts = evaluate(dict(brain.DEFAULT_WEIGHTS), test_days)
        t_score, t_parts = evaluate(weights, test_days)
        s_score, s_parts = evaluate(weights, test_days, "search")
        report = {"weights": weights if t_score < d_score else dict(brain.DEFAULT_WEIGHTS),
                  "learned_weights": weights,
                  "kept": "learned" if t_score < d_score else "default (the learned bias did not do better)",
                  "how": f"imitation of the full search: {n} decisions from 60 synthetic chaos days, averaged perceptron",
                  "agreement_with_search_on_new_days": {"default_bias": agreement(dict(brain.DEFAULT_WEIGHTS)),
                                                        "learned_bias": agreement(weights)},
                  "held_out_60_days": {
                      "default_bias_dive": round(d_score, 1), "learned_bias_dive": round(t_score, 1),
                      "learned_bias_full_search": round(s_score, 1),
                      "parts": {"default_dive": {k: round(v, 2) for k, v in d_parts.items()},
                                "learned_dive": {k: round(v, 2) for k, v in t_parts.items()},
                                "learned_search": {k: round(v, 2) for k, v in s_parts.items()}}},
                  "minutes": round((time.time() - t) / 60, 1)}
        with open(brain.BIAS_FILE, "w") as f:
            json.dump(report, f, indent=2)
        print(json.dumps(report, indent=2))
        return
    if what == "train":
        t = time.time()
        weights, s, history = train()
        test_days = [make_day(5000 + i) for i in range(60)]
        before, b_parts = evaluate(dict(brain.DEFAULT_WEIGHTS), test_days)
        after, a_parts = evaluate(weights, test_days)
        report = {"weights": weights, "trained_on": "40 generations x 6 tries, a fresh batch of 30 synthetic chaos days each generation",
                  "generations": history,
                  "held_out_60_days": {"default_bias": round(before, 1), "trained_bias": round(after, 1),
                                       "default_parts": {k: round(v, 2) for k, v in b_parts.items()},
                                       "trained_parts": {k: round(v, 2) for k, v in a_parts.items()}},
                  "minutes": round((time.time() - t) / 60, 1)}
        with open(brain.BIAS_FILE, "w") as f:
            json.dump(report, f, indent=2)
        print(json.dumps(report, indent=2))
    else:
        test_days = [make_day(9000 + i) for i in range(60)]
        trained = brain.load_weights()
        for name, w, mode in (("default bias, dive only", dict(brain.DEFAULT_WEIGHTS), "dive"),
                              ("trained bias, dive only", trained, "dive"),
                              ("trained bias, full search + alpha-beta", trained, "search")):
            s, parts = evaluate(w, test_days, mode)
            print(f"{name:40s} score {s:7.1f}  " + "  ".join(f"{k} {v:.2f}" for k, v in parts.items()), flush=True)


if __name__ == "__main__":
    main()
