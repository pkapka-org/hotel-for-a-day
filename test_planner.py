"""Offline checks of planner.py and forecast.py. Run: python3 test_planner.py"""
import random
import time

from planner import plan
from forecast import spare_for


def g(gid, options, current=None, staying=False):
    return {"id": gid, "options": options, "current": current, "staying": staying}


def test_swap_saves_the_stranded_guest():
    """The final day: all six bigger rooms on floors 1-2 are taken. Quentin (no needs) could also
    use 303. The plan moves him once, and Rosa gets 204. hotel.py left her without a room."""
    staying = [g("Carla", {103: 0}, 103, True), g("Liam", {104: 0}, 104, True), g("Yusuf", {105: 0}, 105, True),
               g("Elena", {203: 0}, 203, True), g("Priya", {205: 0}, 205, True),
               g("Quentin", {204: 0, 303: 6}, 204, True)]
    rosa = g("Rosa", {103: 0, 104: 0, 105: 10, 203: 0, 204: 0, 205: 10})
    result, key, _ = plan(staying + [rosa])
    assert result["Rosa"] == 204 and result["Quentin"] == 303, result
    assert key[:2] == (0, 1), key            # nobody without a room, one move


def test_no_move_without_a_reason():
    """Same day without Rosa: nobody is moved, even if a move would score a little better."""
    guests = [g("Quentin", {204: 5, 303: 0}, 204, True), g("Liam", {104: 0}, 104, True)]
    result, key, _ = plan(guests)
    assert result == {"Quentin": 204, "Liam": 104} and key[1] == 0, (result, key)


def test_dont_strand_a_later_guest():
    """Tom prefers 101, but 101 is the only room step-free Rosa (arriving later) can use."""
    result, key, _ = plan([g("Tom", {101: 4, 302: 6}), g("Rosa", {101: 0})])
    assert result == {"Tom": 302, "Rosa": 101} and key[0] == 0, result


def test_spare_room_kept_when_possible():
    """A guest with no needs is kept off floor 1 when the forecast wants a floor-1 room spare..."""
    floor1 = {101, 102}
    result, key, _ = plan([g("Ben", {101: 0, 301: 2})], reserve=[(floor1, 2)])
    assert result["Ben"] == 301 and key[2] == 0, (result, key)


def test_spare_room_never_beats_a_guest():
    """...but a spare room never costs a guest their room."""
    result, key, _ = plan([g("Ben", {101: 0})], reserve=[({101}, 1)])
    assert result["Ben"] == 101 and key[:3] == (0, 0, 1), (result, key)


def test_budget_on_a_full_day():
    """20 rooms, 24 guests: always returns a plan, within the time limit."""
    random.seed(7)
    rooms = [f * 100 + i for f in range(1, 5) for i in range(1, 6)]
    guests = [g(f"G{i}", {r: random.randint(0, 20) for r in random.sample(rooms, random.randint(1, 8))})
              for i in range(24)]
    t = time.monotonic()
    result, key, stats = plan(guests, time_limit=0.15)
    assert len(result) == 24 and time.monotonic() - t < 0.5, stats
    assert len({r for r in result.values() if r is not None}) == 24 - key[0]   # no room given twice


def test_spare_rooms_from_a_poisson_rate():
    assert spare_for(0.0) == 0
    assert spare_for(0.2) == 0        # P(another booking) = 18%: under the 30% risk
    assert spare_for(0.5) == 1        # 39%: keep one
    assert spare_for(5.0) == 2        # capped


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print(f"ok   {name}")
    print("all checks passed")
