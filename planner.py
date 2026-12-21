"""planner.py: plan every guest's room together, on a scratch copy, with backtracking.

hotel.py decides one guest at a time, greedily, and never revisits a decision. This module
places all known guests of the day at once on a copy of the state. It is a depth-first search
over a decision tree, one level per guest and one branch per room the guest may have. When a
guest is left with nothing, it backs up and tries another branch higher up.

A guest who is already staying may be moved, but a move costs. So the search only moves
someone when that gives a room to a guest who would otherwise get none. That is the "augmenting
path" from matching theory: move a guest without special needs one room over to free theirs.

Plans are compared as tuples, left to right (lexicographic):

    (guests without a room, moves, spare rooms missing, cost)

so a placed guest beats any number of moves, a saved move beats any spare room, and a spare
room beats any comfort wish. Spare rooms are the reserve that forecast.py asks for: rooms of a
scarce kind (floor 1, family) kept empty for guests who have not booked yet.

Pure Python, no hotel state: hotel_v2.py builds the input, test_planner.py checks it offline.
"""
import time


def plan(guests, reserve=(), node_limit=500000, time_limit=0.2):
    """Find the best plan within the budget.

    guests   list of dicts:
               id        booking id
               options   {room: cost} for every room the guest may have (hard rules already met)
               current   the room the guest holds now, or None
               staying   True if the guest is in the hotel: giving them another room is a move
    reserve  list of (set of rooms, how many of them to keep spare)

    Returns (plan, key, stats): plan maps every guest id to a room or None, key is the plan's
    tuple, stats says how many branches were searched and whether the search finished.
    """
    # A guest no room fits can't be helped: count them once and search the rest.
    hopeless = [g for g in guests if not g["options"]]
    # Hardest guest first (fewest options): dead ends show up near the top of the tree,
    # where backing up is cheap. The guest's current room is tried first, then the cheapest.
    order = sorted((g for g in guests if g["options"]),
                   key=lambda g: (len(g["options"]), not g["staying"], str(g["id"])))
    branches = [sorted(g["options"].items(), key=lambda rc: (rc[0] != g["current"], rc[1], rc[0]))
                for g in order]
    best = {"key": None, "plan": None}
    used, chosen = set(), {g["id"]: None for g in hopeless}

    # Cheapest possible cost of the guests from i on (a guest left out costs 0): a lower bound.
    least = [0] * (len(branches) + 1)
    for i in range(len(branches) - 1, -1, -1):
        least[i] = least[i + 1] + min(0, min(c for _, c in branches[i]))

    def surely_unplaced(i):
        """Lower bound: guests still to place whose every room is already taken on this branch."""
        return sum(1 for opts in branches[i:] if all(room in used for room, _ in opts))

    # The fewest guests any plan must leave without a room, exactly: guests minus a maximum
    # matching. No branch may leave out more, which cuts most of the tree at once.
    fewest_unplaced = len(hopeless) + len(order) - max_matching(branches)
    nodes = 0
    deadline = time.monotonic() + time_limit
    finished = True

    def missing():
        return sum(max(0, keep - len(rooms - used)) for rooms, keep in reserve)

    def leaf(unplaced, moves, cost):
        key = (unplaced, moves, missing(), cost)
        if best["key"] is None or key < best["key"]:
            best["key"], best["plan"] = key, dict(chosen)

    def search(i, unplaced, moves, cost):
        nonlocal nodes, finished
        nodes += 1
        if unplaced + surely_unplaced(i) > fewest_unplaced:
            return                          # this branch leaves out a guest it didn't have to
        if best["key"] is not None:
            # Every part of the tuple only gets worse deeper down (spare rooms can only be used
            # up), so this is a lower bound on any plan below: prune if it can't beat the best.
            if (unplaced + surely_unplaced(i), moves, missing(), cost + least[i]) >= best["key"]:
                return
            if nodes > node_limit or time.monotonic() > deadline:
                finished = False            # out of budget: keep the best plan found so far
                return
        if i == len(order):
            leaf(unplaced, moves, cost)
            return
        g = order[i]
        for room, c in branches[i]:
            if room in used:
                continue
            moved = 1 if g["staying"] and g["current"] is not None and room != g["current"] else 0
            used.add(room)
            chosen[g["id"]] = room
            search(i + 1, unplaced, moves + moved, cost + c)
            used.discard(room)
        chosen[g["id"]] = None              # the last branch: this guest gets no room
        search(i + 1, unplaced + 1, moves, cost)
        del chosen[g["id"]]

    search(0, len(hopeless), 0, 0)
    if best["plan"] is None:                # budget gone before the first full plan: rare
        best["plan"] = dict(chosen) | {g["id"]: None for g in order if g["id"] not in chosen}
        best["key"] = (len(guests), 0, missing(), 0)
    return best["plan"], best["key"], {"branches": nodes, "finished": finished}


def max_matching(branches):
    """Kuhn's algorithm: the largest number of guests that can each get a different room.
    For each guest, look for an augmenting path: a free room, or a room whose guest can be
    moved along to another room, and so on. The same idea as the swap that frees a room."""
    holder = {}                             # room -> index of the guest matched to it

    def augment(i, seen):
        for room, _ in branches[i]:
            if room not in seen:
                seen.add(room)
                if room not in holder or augment(holder[room], seen):
                    holder[room] = i
                    return True
        return False

    return sum(augment(i, set()) for i in range(len(branches)))
