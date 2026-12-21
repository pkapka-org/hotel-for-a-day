#!/usr/bin/env python3
"""hotel_v2.py: hotel.py with a planner that looks ahead, backs up, and keeps rooms spare.

    python3 hotel_v2.py                    run the day (same keys, live.json and logs as hotel.py)
    python3 hotel_v2.py GET /rooms         one request by hand
    python3 forecast.py                    relearn the spare-room forecast from logs/
    python3 test_planner.py                offline checks of the planner

hotel.py is left exactly as it ran on the final day. This file changes three things, on top of it:

1. Rooms are planned for all known guests together (planner.py): a search tree with
   backtracking on a scratch copy, instead of one greedy, final choice per guest.
2. One justified kind of move: a guest who is staying may be moved when that is the only way to
   give another guest a room. hotel.py never did this, and lost Rosa Singh on the final day.
3. Spare rooms: a forecast learned from past days (forecast.py) says how many floor-1 and family
   rooms to keep empty, and the cleaners keep them clean, so a late booking or a notice that
   closes rooms finds somewhere to go.

Everything else (messages, the notice, repairs, the API, live.json) is hotel.py's own code.
"""
import sys

import hotel
from hotel import Hotel, Api, ApiError, KEY, HOTEL_KEY_FILE, GEMINI_KEY, LOOKAHEAD, SIZE, log, minutes
from planner import plan
from forecast import Forecast

DIRTY_COST = 3          # a room that still needs cleaning is a little worse than a ready one
REHOLD_COST = 15        # changing the room promised to a guest who has not arrived yet


class PlannerHotel(Hotel):

    def __init__(self, api, forecast):
        super().__init__(api)
        self.forecast = forecast
        self.last_key = None
        self.last_spare = None
        self.waiting_for = {}       # booking -> room it waits for (logged once)
        self.out_of_band = set()    # flow measures outside the band, as last logged

    # ---- the plan

    def ids(self, bid):
        """The names a room's occupied_by may use for this guest."""
        return {str(bid), str(self.booking(bid).get("guest"))}

    def staying(self, bid):
        return bid in self.arrived and self.room_of.get(bid) is not None

    def needs_room_now(self, bid):
        if bid in self.arrived:
            return True
        arrive = minutes(self.booking(bid).get("arrival_time"))
        return arrive is not None and arrive <= self.now + LOOKAHEAD

    def spare_kinds(self, usable):
        """The reserve the forecast asks for: (rooms of that kind, how many to keep empty)."""
        want = self.forecast.spare(self.now)
        if want != self.last_spare:
            self.last_spare = want
            log("Spare rooms to keep (forecast): " + ", ".join(f"{k} {n}" for k, n in want.items()))
        kinds = {"floor 1": {n for n in usable if n // 100 == 1},
                 "family": {n for n in usable if SIZE.get(self.room_type(n), 1) == 3}}
        return [(kinds[k], n) for k, n in want.items() if k in kinds and n]

    def guest_rows(self):
        """Every guest in play, with each room they may have and what it costs.
        Rooms another staying guest is in are allowed: the plan may move that guest."""
        guests = [b for b in self.active()]
        known = set().union(*(self.ids(b) for b in guests)) if guests else set()
        usable = {n for n, r in self.rooms.items()
                  if n not in self.blocked() and (not r.get("occupied_by") or str(r["occupied_by"]) in known)}
        rows = []
        for bid in guests:
            cur = self.room_of.get(bid)
            stay = self.staying(bid)
            options = {}
            for n in usable:
                if not self.fits(n, bid):
                    continue
                occupant = self.rooms[n].get("occupied_by")
                theirs = n == cur or (occupant and str(occupant) in self.ids(bid))
                if stay and not theirs and (occupant or (not self.ready(n) and self.fits(cur, bid))):
                    continue                # a move goes only into an empty, ready room (or, for a
                                            # guest who must leave a closed room, one being cleaned)
                cost = self.score(n, bid)
                if not self.ready(n) and not theirs:
                    cost += DIRTY_COST
                if cur is not None and n != cur and not stay:
                    cost += REHOLD_COST
                options[n] = cost
            rows.append({"id": bid, "options": options, "current": cur, "staying": stay})
        return rows, usable

    def make_plan(self):
        rows, usable = self.guest_rows()
        result, key, stats = plan(rows, self.spare_kinds(usable))
        if key != self.last_key:
            self.last_key = key
            log(f"Plan for {len(rows)} guests (searched {stats['branches']} branches"
                + ("" if stats["finished"] else ", stopped at the time limit")
                + f"): {key[0]} without a room, {key[1]} moves, {key[2]} spare rooms short")
        return result

    # ---- carrying out the plan: only what is needed now

    def plan_rooms(self):
        result = self.make_plan()
        self.short = []
        self.swap_rooms = set()     # rooms a planned move waits for: cleaned first
        now_guests = [b for b in self.active() if self.needs_room_now(b) and self.retry_at.get(b, -1) <= self.now]
        wanted = {result[b]: b for b in now_guests if result.get(b) is not None and not self.staying(b)}

        def available(n, bid):
            return n is not None and self.ready(n) and self.free_for(n, bid)

        planned_for = {r: b for b, r in result.items() if r is not None}

        def fallback(bid, avoid=None, must=False):
            """The planned room isn't ready: hotel.py's pick among ready rooms the plan does not
            give to anyone else, so a fallback never takes the room a swap depends on. A guest
            who must leave a closed room (must=True) may take a planned room as a last resort."""
            taken = {r for r, b in planned_for.items() if b != bid}
            room = self.pick(bid, taken | {avoid})
            if room is None and must:
                room = self.pick(bid, {avoid})
            return room

        # 1. Rooms promised to guests not here yet: re-promise when the room is closed, or when the
        #    plan gives it to someone who needs it sooner (a guest arriving now, or a guest who must
        #    move into it). This runs first, so the rooms are free before anyone moves in.
        for bid in [b for b in self.active() if b not in self.arrived and self.room_of.get(b) is not None]:
            cur, new = self.room_of[bid], result.get(bid)
            taker = planned_for.get(cur)
            if not self.fits(cur, bid):
                room = new if new != cur and available(new, bid) else fallback(bid, avoid=cur)
                if room is not None:
                    self.assign(bid, room, f"re-promised: room {cur} no longer suits them")
            elif taker not in (None, bid) and (taker in wanted.values() or self.staying(taker)) \
                    and new != cur and available(new, bid):
                self.assign(bid, new, f"re-promised: room {cur} goes to {self.name(taker)}")

        # 2. Moves, only for a reason.
        for bid in [b for b in self.active() if self.staying(b) and self.retry_at.get(b, -1) <= self.now]:
            cur, new = self.room_of[bid], result.get(bid)
            if not self.fits(cur, bid):
                # The room was closed or a rule changed: they must move, to the planned room if it
                # is ready, else to hotel.py's own pick; if none is ready, get one cleaned.
                room = new if new != cur and available(new, bid) else fallback(bid, avoid=cur, must=True)
                if room is not None:
                    self.assign(bid, room, "the room no longer suits them" + (" (room closed)" if cur in self.blocked() else ""))
                else:
                    self.short.append(bid)
                continue
            if new is None or new == cur or cur not in wanted:
                continue
            other = wanted[cur]
            if self.empty_rooms_for(other, avoid={cur} | {r for r, b in planned_for.items() if b != other}):
                continue                    # the other guest has another room, ready or soon: no move
            if available(new, bid):
                self.assign(bid, new, f"to free room {cur} for {self.name(other)}, who has no other room")
            elif new not in self.blocked():
                self.swap_rooms.add(new)    # the swap waits for this room to be cleaned

        # 3. Rooms for guests who need one now, hardest first (same order as hotel.py).
        def order(bid):
            here = bid in self.arrived
            return not here, 0 if here else minutes(self.booking(bid).get("arrival_time")) or 0, len(self.rows_options(bid))
        for bid in sorted((b for b in now_guests if not self.staying(b)), key=order):
            new, cur = result.get(bid), self.room_of.get(bid)
            if cur is not None and self.fits(cur, bid) and self.free_for(cur, bid) and (new == cur or not available(new, bid)):
                continue                    # the room promised earlier is still good
            # The planned room if it is ready now; if it isn't, hotel.py's own pick as a fallback.
            # If the plan gives this guest no room, the rooms that exist went to guests the plan
            # rates harder to place: wait, and let the cleaners prepare one.
            room = new if available(new, bid) else fallback(bid) if new is not None else None
            if room is None:
                self.short.append(bid)
                if self.waiting_for.get(bid) != new:
                    self.waiting_for[bid] = new
                    log(f"No ready room for {self.name(bid)} yet"
                        + (f": waiting for room {new} to be freed or cleaned" if new else ": the plan has none for them yet"))
                continue
            arrive = minutes(self.booking(bid).get("arrival_time")) or 0
            if bid not in self.arrived and arrive > self.now + 30 and self.waste(room, bid) > 0:
                self.short.append(bid)      # too early for a bigger room: a better fit may be cleaned
                continue
            self.assign(bid, room, "planned" if room == new else "the planned room isn't ready")

    def pick(self, bid, avoid):
        """hotel.py's choose(), with a set of rooms to avoid instead of one."""
        options = [n for n in self.rooms
                   if n not in avoid and self.fits(n, bid) and self.free_for(n, bid) and self.ready(n)]
        if len(options) < 2:
            return options[0] if options else None
        free = {n for n, r in self.rooms.items()
                if n not in self.blocked() and not self.holder(n) and not r.get("occupied_by")}
        later = [b for b in self.active() if b != bid and b not in self.arrived and not self.room_of.get(b)]
        wants = {b: {n for n in free if self.fits(n, b)} for b in later}
        best = self.placeable(free, wants)
        stranded = {n: best - self.placeable(free - {n}, wants) for n in options}
        return min(options, key=lambda n: (stranded[n], self.score(n, bid), n))

    def empty_rooms_for(self, bid, avoid=()):
        """Rooms that fit this guest and that nobody holds, is in, or is planned into (avoid),
        ready or still to be cleaned."""
        return [n for n in self.rooms if n not in avoid and self.fits(n, bid) and not self.holder(n)
                and not self.rooms[n].get("occupied_by")]

    def rows_options(self, bid):
        return [n for n in self.rooms if self.fits(n, bid)]

    def choose(self, bid, avoid=None):
        """Early check-in (hotel.py's answer() calls this): the room the whole-day plan gives
        this guest, if it is ready now. Unlike hotel.py, this can't take a room a later guest needs."""
        room = self.make_plan().get(bid)
        if room is not None and room != avoid and self.ready(room) and self.free_for(room, bid):
            return room
        return None

    # ---- the optimum flow band: where the hotel should stay, and how the loop steers back

    # Inside every limit, the hotel is in a good position for whatever comes next. The spare-room
    # targets are not here: they come from the forecast and fall as the day goes on.
    FLOW_BAND = {
        "guests waiting for a room": 0,         # at most
        "dirty empty rooms": 3,                 # at most
        "oldest dirty room, minutes": 180,      # at most: well inside the 4-hour cleaning limit
        "urgent repairs waiting": 0,            # at most
    }
    LEVERS = {
        "guests waiting for a room": "cleaners to rooms a waiting guest fits",
        "dirty empty rooms": "cleaners to the oldest dirty rooms",
        "oldest dirty room, minutes": "cleaners to rooms near the 4-hour limit",
        "urgent repairs waiting": "repair person to the urgent job first",
        "spare floor 1 rooms ready": "cleaners to floor-1 rooms; plan keeps one empty",
        "spare family rooms ready": "cleaners to family rooms; plan keeps one empty",
    }

    def flow(self):
        """Every measure of the band: name -> (value, limit, in band?)."""
        usable = {n for n in self.rooms if n not in self.blocked()}
        measures = {}
        for kind, (rooms, keep) in zip(("floor 1", "family"), self.kind_sets(usable)):
            ready = sum(1 for n in rooms if self.ready(n) and not self.holder(n) and not self.rooms[n].get("occupied_by"))
            measures[f"spare {kind} rooms ready"] = (ready, keep, ready >= keep)        # at least
        empty_dirty = [n for n, r in self.rooms.items() if not r.get("clean") and not r.get("occupied_by")]
        oldest = max((self.now - self.dirty_since.get(n, self.now) for n in empty_dirty), default=0)
        for name, value in (("guests waiting for a room", len(self.short)),
                            ("dirty empty rooms", len(empty_dirty)),
                            ("oldest dirty room, minutes", oldest),
                            ("urgent repairs waiting", sum(1 for job in self.repairs if job["urgent"]))):
            measures[name] = (value, self.FLOW_BAND[name], value <= self.FLOW_BAND[name])
        return measures

    def steer(self):
        """Like a thermostat: compare every measure with the band on every pass. When the hotel
        leaves the band, log which measure drifted and which lever pulls it back; log again when
        it is back in. Returns the measures that are out of band."""
        measures = self.flow()
        out = {k for k, (_, _, ok) in measures.items() if not ok}
        if out != self.out_of_band:
            if out:
                log("Flow out of band: " + "; ".join(f"{k} {measures[k][0]} (band {'>=' if 'spare' in k else '<='} "
                                                    f"{measures[k][1]})" for k in sorted(out))
                    + ". Steering: " + "; ".join(self.LEVERS[k] for k in sorted(out)))
            else:
                log("Flow back in band")
            self.out_of_band = out
        return out

    def report_line(self):
        """The whole band in one line, every few seconds."""
        measures = self.flow()
        state = "in band" if all(ok for _, _, ok in measures.values()) else "OUT of band"
        log(f"-- flow {state}: " + "; ".join(f"{k} {v}/{lim}" + ("" if ok else " !")
                                            for k, (v, lim, ok) in measures.items()))

    def kind_sets(self, usable):
        want = self.forecast.spare(self.now)
        return [({n for n in usable if n // 100 == 1}, want.get("floor 1", 0)),
                ({n for n in usable if SIZE.get(self.room_type(n), 1) == 3}, want.get("family", 0))]

    # ---- the cleaners are the main lever

    def send_cleaners(self):
        """hotel.py's cleaner rule, steered by the flow band. Order of dirty rooms:
        1. rooms a waiting guest fits (or that the notice closed)
        2. rooms near the 4-hour limit, when the oldest dirty room is out of band
        3. rooms of a kind whose spare count is out of band (floor 1, family)
        4. then the oldest first."""
        out = self.steer()
        for n in list(self.cleaning):
            r = self.rooms.get(n, {})
            if (r.get("clean") and not r.get("cleaner_inside")) or self.now - self.cleaning[n] > 60:
                del self.cleaning[n]
        busy = set(self.cleaning) | {n for n, r in self.rooms.items() if r.get("cleaner_inside")}
        free = int(self.live.get("cleaners", 2)) - len(busy)
        if free <= 0:
            return
        staying = {r for b, r in self.room_of.items() if b in self.arrived and b not in self.gone}
        dirty = [n for n, r in self.rooms.items()
                 if not r.get("clean") and n not in busy and n not in staying and not r.get("occupied_by")]
        needed = {n for bid in self.short for n in dirty if self.fits(n, bid) and self.free_for(n, bid)}
        needed |= self.blocked() & set(dirty)
        needed |= getattr(self, "swap_rooms", set()) & set(dirty)
        overdue = set()
        if "oldest dirty room, minutes" in out:
            limit = self.FLOW_BAND["oldest dirty room, minutes"]
            overdue = {n for n in dirty if self.now - self.dirty_since.get(n, self.now) >= limit}
        usable = {n for n in self.rooms if n not in self.blocked()}
        spare = set()
        for kind, (rooms, keep) in zip(("floor 1", "family"), self.kind_sets(usable)):
            if f"spare {kind} rooms ready" in out:
                spare |= rooms & set(dirty)
        dirty.sort(key=lambda n: (n not in needed, n not in overdue, n not in spare,
                                  self.dirty_since.get(n, self.now), n))
        for n in dirty[:free]:
            try:
                self.api.call("POST", "/clean", {"room": self.rooms[n].get("room", n)})
            except ApiError as e:
                log(f"Could not clean room {n}: {e}")
                continue
            self.cleaning[n] = self.now
            waited = self.now - self.dirty_since.get(n, self.now)
            why = (", a guest needs it" if n in needed else ", near the 4-hour limit" if n in overdue
                   else ", to restore a spare room" if n in spare else "")
            log(f"Cleaner sent to room {n} (dirty for {waited} min{why})")


def main():
    if not KEY:
        sys.exit(f"No hotel key. Save the key from the test page in:\n    {HOTEL_KEY_FILE}\n"
                 "or set HOTEL_KEY for this run.")
    print(f"Hotel key: read ({len(KEY)} characters). Gemini: "
          + ("on" if GEMINI_KEY else "off, keyword rules only") + ". Planner: on.", flush=True)
    api = Api()
    if len(sys.argv) > 2:
        body = hotel.json.loads(sys.argv[3]) if len(sys.argv) > 3 else None
        print(hotel.json.dumps(api.call(sys.argv[1].upper(), sys.argv[2], body), indent=2))
        return
    PlannerHotel(api, Forecast.load()).run()


if __name__ == "__main__":
    main()
