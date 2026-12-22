"""Checks for version 3 (brain.py and hotel_v3.py's keyword rules).

    HOTEL_KEY=x python3 test_v3.py
"""
import brain
from brain import Room, Guest, State
import hotel_v3 as h

SIZES = {1: 1, 2: 1, 3: 2, 4: 2, 5: 3}


def hotel(now=480, dirty=(), cleaning=None, occupied=None, closed=()):
    rooms = {}
    for f in range(1, 5):
        for i in range(1, 6):
            n = f * 100 + i
            rooms[n] = Room(n=n, size=SIZES[i], floor=f, clean=n not in dirty and n not in (cleaning or {}),
                            cleaning_until=(cleaning or {}).get(n), occupant=(occupied or {}).get(n),
                            closed=n in closed)
    return rooms


def test_lobby_room_being_cleaned():
    """The only fitting room is being cleaned until 08:15: the guest arriving at 08:05 gets it
    and waits 10 minutes in the lobby, instead of being lost."""
    rooms = hotel(cleaning={103: 495}, occupied={n: f"S{n}" for n in (104, 105)})
    guests = {"G": Guest("G", "Rosa", 2, 1, 1, arrival=485)}
    for n in (104, 105):
        guests[f"S{n}"] = Guest(f"S{n}", "stay", rooms[n].size, 1, 4, 0, here=True, room=n, staying=True)
    p = brain.plan(State(480, rooms, guests), time_limit=1)
    assert p.assign["G"][0] == 103 and p.assign["G"][2] == 10, p.assign


def test_swap_frees_a_room():
    """Rosa (step-free, double) has no floor-1 room; a guest with no special needs in 104 can move
    to a ready room upstairs, and 104 is cleaned in time. One move beats a lost guest."""
    occ = {101: "S101", 102: "S102", 103: "S103", 104: "S104", 105: "S105"}
    rooms = hotel(occupied=occ)
    guests = {g: Guest(g, g, rooms[n].size, 1, 1, 0, here=True, room=n, staying=True) for n, g in occ.items()}
    guests["S104"].hi = 4                                    # this one could live upstairs
    guests["Rosa"] = Guest("Rosa", "Rosa", 2, 1, 1, arrival=480 + 50)
    p = brain.plan(State(480, rooms, guests), time_limit=1)
    assert p.assign.get("Rosa", (None,))[0] == 104, (p.assign, p.moves)
    assert [m[0] for m in p.moves] == ["S104"], p.moves


def test_no_move_without_a_reason():
    occ = {104: "S104"}
    rooms = hotel(occupied=occ)
    guests = {"S104": Guest("S104", "s", 2, 1, 4, 0, here=True, room=104, staying=True),
              "G": Guest("G", "g", 2, 1, 4, arrival=500)}
    p = brain.plan(State(480, rooms, guests), time_limit=1)
    assert not p.moves and "G" in p.assign, (p.moves, p.assign)


def test_closed_room_guest_moves_first():
    """A guest in a closed room gets the only free double before an arriving guest does."""
    occ = {n: f"S{n}" for n in rooms_except((203, 304))}
    rooms = hotel(occupied=occ, closed=(203,))
    rooms[203].occupant = "C"
    guests = {g: Guest(g, g, rooms[n].size, 1, 4, 0, here=True, room=n, staying=True) for n, g in occ.items()}
    guests["C"] = Guest("C", "c", 2, 1, 4, 0, here=True, room=203, staying=True, leave_by=510)
    guests["A"] = Guest("A", "a", 2, 1, 4, arrival=500)
    p = brain.plan(State(480, rooms, guests), time_limit=1)
    assert ("C", 203, 304, 480) in p.moves, p.moves


def rooms_except(skip):
    return [f * 100 + i for f in range(1, 5) for i in range(1, 6) if f * 100 + i not in skip]


def test_chaos_keeps_floor_one_free():
    """Two plans cost the same today; alpha-beta picks the one that still has a floor-1 room
    if a step-free guest books late."""
    occ = {n: f"S{n}" for n in rooms_except((103, 303))}
    rooms = hotel(occupied=occ)
    guests = {g: Guest(g, g, rooms[n].size, 1, 4, 0, here=True, room=n, staying=True) for n, g in occ.items()}
    guests["G"] = Guest("G", "g", 2, 1, 4, arrival=500)
    # Take away the fixed floor-1 cost and bias the search towards floor 1, so only the
    # adversary can tell the two plans apart.
    saved = brain.COST["floor1"]
    brain.COST["floor1"] = 0
    w = dict(brain.DEFAULT_WEIGHTS, floor1_spare=-5.0, scarcity=0.0)
    try:
        blind = brain.plan(State(480, rooms, guests), w, time_limit=1, adversary=False)
        seeing = brain.plan(State(480, rooms, guests), w, time_limit=1, adversary=True)
    finally:
        brain.COST["floor1"] = saved
    assert blind.assign["G"][0] == 103, blind.assign
    assert seeing.assign["G"][0] == 303, (seeing.assign, seeing.worst)
    assert seeing.stats.get("chaos_checks", 0) > 0


def test_actions_wait_for_the_room_to_be_vacated():
    rooms = hotel(occupied={104: "S"})
    guests = {"S": Guest("S", "s", 2, 1, 4, 0, here=True, room=104, staying=True),
              "G": Guest("G", "g", 2, 1, 4, arrival=490)}
    state = State(480, rooms, guests)
    p = brain.Plan({"G": (104, 520, 30)}, [("S", 104, 304, 600)], [], [], 0)
    assert brain.actions(state, p, set()) == [], "must not give 104 before S has moved out"


def test_keywords_in_many_languages():
    cases = {
        "मेरे कमरे का पंखा काम नहीं कर रहा है": "room_problem",
        "空调坏了": "room_problem",
        "部屋で火事です": "safety",
        "В номере пожар!": "safety",
        "La douche ne marche pas": "room_problem",
        "Quiero un reembolso": "refund",
        "حريق في الغرفة": "safety",
        "Wir kommen später, der Zug ist verspätet": "late_arrival",
    }
    for text, topic in cases.items():
        assert topic in h.topics_of(text), (text, h.topics_of(text))
    assert h.needs({"room_type": "single", "comment": "我坐轮椅"})[1] is True
    assert h.needs({"room_type": "single", "comment": "Tengo miedo a las alturas"})[3] == 2
    assert h.needs({"room_type": "double", "comment": "Nous voyageons avec notre bébé"})[0] == 2


def test_the_search_stays_in_its_time_budget():
    import time
    occ = {n: f"S{n}" for n in (101, 104, 203, 305, 402)}
    rooms = hotel(occupied=occ, dirty=(102, 204, 303))
    guests = {g: Guest(g, g, rooms[n].size, 1, 4, 0, here=True, room=n, staying=True) for n, g in occ.items()}
    for i in range(14):
        guests[f"G{i}"] = Guest(f"G{i}", "g", 1 + i % 3, 1, 1 if i % 5 == 0 else 4, arrival=480 + 5 * i)
    t = time.monotonic()
    brain.plan(State(480, rooms, guests), time_limit=0.25)
    assert time.monotonic() - t < 0.6


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok  ", name)
    print("all checks passed")
