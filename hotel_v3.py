#!/usr/bin/env python3
"""Version 3: runs the Azzurro hotel for one day. No AI service: keyword rules in 11 languages.

    python3 hotel_v3.py                  run the day (start it on the test page first)
    python3 hotel_v3.py GET /rooms       one request by hand

Read it from the big picture down to the details. Each level only uses the levels below it:

    LEVEL 1  THE DAY       run(): wait for the start, then one pass every half second until the end
    LEVEL 2  ONE PASS      sense -> picture -> decide -> act, each phase timed by the clock
    LEVEL 3  THE PHASES    reading events/rooms/bookings, building the picture, acting, replying
    LEVEL 4  THE DETAILS   guest keywords (11 languages), the notice, time parsing, the API

The decisions themselves are in brain.py: the room x time matrix, the biased search with
backtracking, and minimax with alpha-beta against chaos. The bias is trained by chaos.py.

The lobby is the waiting room. A guest who arrives before their room is clean waits there
(at most 30 minutes), so no room is kept empty as a buffer, and a guest whose room is being
repaired is not moved: the repair person works while they wait.

Change things while it runs by saving live.json:
    {"blocked_rooms": [203], "cleaners": 1, "child_max_floor": 2}
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

import brain
from brain import Room, Guest, State

HERE = os.path.dirname(os.path.abspath(__file__))
KEY_FOLDER = os.environ.get("AZZURRO_KEYS") or os.path.dirname(HERE)
HOTEL_KEY_FILE = os.environ.get("HOTEL_KEY_FILE") or os.path.join(KEY_FOLDER, "hotel key.txt")
BASE = os.environ.get("HOTEL_BASE", "https://ai-interview.azzurrohotels.com/api/hotel/v1")
LOG_DIR = os.path.join(HERE, "logs")
LIVE_FILE = os.path.join(HERE, "live.json")

SEND_GAP = 0.25          # seconds between requests: at most 4 a second (the limit is 5)
PASS_EVERY = 0.5         # seconds between passes
DECIDE_BUDGET = 0.25     # seconds the brain may think in one pass
SIZE = {"single": 1, "double": 2, "family": 3}
TYPE_BY_LAST_DIGIT = {1: "single", 2: "single", 3: "double", 4: "double", 5: "family"}


def read_secret(path):
    try:
        with open(os.path.expanduser(path)) as f:
            return f.read().strip()
    except OSError:
        return ""


KEY = os.environ.get("HOTEL_KEY", "").strip() or read_secret(HOTEL_KEY_FILE)


# ================================================================ LEVEL 1: THE DAY

class Hotel:
    """Holds what we know, and runs the day."""

    def __init__(self, api):
        self.api = api
        self.clock = Clock()
        api.clock = self.clock
        self.rooms = {}            # room -> latest row from GET /rooms
        self.report = {}           # booking id -> row from GET /bookings (can be an hour old)
        self.news = {}             # booking id -> newer facts from events
        self.arrived = set()
        self.gone = set()
        self.room_of = {}          # booking id -> the room we gave them
        self.dirty_since = {}
        self.cleaning = {}         # room -> minute a cleaner was sent
        self.repairs = []          # waiting repair jobs, urgent first
        self.repair_free_at = 0
        self.messages = []
        self.closed = {}           # room -> (open again at minute or None, guests out by minute)
        self.early = {}            # booking -> minute they asked to come early
        self.live = {}
        self.after, self.seen = 0, set()
        self.weights = brain.load_weights()
        self.damage = {}           # the adversary's memory: how much each kind of chaos hurt
        self.plan = None
        self.dirty_ok = True       # may a room still being cleaned be given? (off if the hotel refuses)
        self.said = set()          # log lines said once

    def run(self):
        """LEVEL 1. Wait for the day, then pass after pass until the hotel says it is over."""
        log_open()
        log("Waiting for the day to start (start it on the test page)...")
        while self.day_state() != "open":
            time.sleep(2)
        log(f"The day is open. Bias: {self.weights}")
        while True:
            try:
                if self.one_pass() == "over":
                    break
            except ApiError as e:
                if e.status == 410:
                    break
                log(f"Skipped a beat: {e}")
            except Exception as e:             # never let one odd answer stop the hotel
                import traceback
                where = traceback.extract_tb(e.__traceback__)[-1]
                log(f"Unexpected problem, carrying on: {e!r} (line {where.lineno}: {where.line})")
            time.sleep(max(0.0, PASS_EVERY - self.clock.elapsed()))
        log("The day is over. See the score on the test page.")

    # ============================================================ LEVEL 2: ONE PASS

    def one_pass(self):
        """LEVEL 2. Sense what changed, build the picture, decide, act. Timed by the clock."""
        c = self.clock
        c.start_pass()

        self.sense()                                   # events, rooms, bookings, live.json
        c.mark("sense")

        self.answer_messages()                         # safety answers are never late
        c.mark("reply")

        state = self.picture()                         # rooms x guests x time, as the brain sees them
        budget = max(0.05, min(DECIDE_BUDGET, c.left() - 0.15))
        self.plan = brain.plan(state, self.weights, time_limit=budget, damage=self.damage)
        c.mark("decide")

        self.act(state, self.plan)                     # moves, rooms, cleaners, repairs
        c.mark("act")

        if c.pass_no % 20 == 0:
            self.status_report(state)
        if c.pass_no % 15 == 0 and self.day_state() == "finished":
            return "over"
        return "ok"

    # ============================================================ LEVEL 3: THE PHASES

    # ---- sense

    def sense(self):
        self.load_live()
        self.reopen_rooms()
        self.read_events()
        self.load_rooms()
        if self.clock.pass_no % 10 == 1:
            self.load_bookings()

    # ---- picture: what the brain sees

    def picture(self):
        """Turn what we know into the brain's State: every room and every guest still in play."""
        now = self.clock.now
        blocked = self.blocked()
        staying_in = {}                                # room -> booking staying in it
        for n, r in self.rooms.items():
            occ = r.get("occupied_by")
            if occ:
                staying_in[n] = self.bid_of(occ)
        rooms = {}
        for n, r in self.rooms.items():
            occ = staying_in.get(n)
            out = None
            if occ:
                out = minutes(self.booking(occ).get("checkout_due"))
                out = out if out is not None and out >= now else None
            sent = self.cleaning.get(n)
            rooms[n] = Room(n=n, size=SIZE.get(self.room_type(n), 1), floor=n // 100,
                            clean=bool(r.get("clean")) and not r.get("cleaner_inside"),
                            cleaning_until=(max(now + 1, sent + brain.CLEAN_MIN) if sent is not None
                                            else now + brain.CLEAN_MIN // 2 if r.get("cleaner_inside") else None),
                            occupant=occ, free_at=out, closed=n in blocked,
                            dirty_since=self.dirty_since.get(n))
        guests = {}
        for bid in self.active():
            b = self.booking(bid)
            size, step_free, lo, hi, text = needs(b, self.live.get("child_max_floor"))
            room = self.room_of.get(bid)
            staying = room is not None and staying_in.get(room) == bid
            arrival = minutes(b.get("arrival_time"))
            if bid in self.early:
                arrival = min(arrival or now, self.early[bid])
            if arrival is None:
                arrival = now if bid in self.arrived else now + 24 * 60
            leave_by = None
            if staying and room in self.closed:
                leave_by = self.closed[room][1]
            guests[bid] = Guest(gid=bid, name=self.name(bid), size=size, lo=lo, hi=hi,
                                arrival=arrival, here=bid in self.arrived, room=room,
                                staying=staying, wishes=self.wishes(bid, text), leave_by=leave_by)
        return State(now=now, rooms=rooms, guests=guests, cleaners=int(self.live.get("cleaners", 2)))

    def wishes(self, bid, text):
        """Soft wishes from a comment, as a cost per room (negative = wanted)."""
        out = {}
        for n in self.rooms:
            floor, c = n // 100, 0
            if has(HIGH_WORDS, text):
                c += (4 - floor) * 3
            if has(LOW_WORDS, text):
                c += (floor - 1) * 3
            if str(n) in re.findall(r"\b\d{3}\b", text):
                c -= 20                                # "same room as last time, 304"
            for other in self.active():                # "next to the Rossi family"
                surname = (str(self.booking(other).get("guest") or "").split() or [""])[-1]
                if other != bid and len(surname) > 2 and has(rf"\b{re.escape(surname)}\b", text):
                    theirs = self.room_of.get(other)
                    if theirs:
                        c += abs(n - theirs) * 2 if theirs // 100 == floor else 30
            if c:
                out[n] = c
        return out

    # ---- act

    def act(self, state, plan):
        """Carry out the plan's next steps, then the repair person."""
        dirty = {n for n, r in self.rooms.items()
                 if not r.get("clean") and not r.get("occupied_by") and n not in self.cleaning
                 and not r.get("cleaner_inside")}
        for kind, who, room in brain.actions(state, plan, dirty):
            if kind == "move":
                self.assign(who, room, "moved")
            elif kind == "assign":
                if not self.dirty_ok and not state.rooms[room].clean:
                    continue
                self.assign(who, room, "planned")
            elif kind == "clean":
                self.send_cleaner(room, plan)
        for gid in plan.lost:
            self.once(f"lost:{gid}", f"No room in time for {self.name(gid)} in any plan the search found")
        for gid in getattr(plan, "stuck", []):
            self.once(f"stuck:{gid}", f"No room ready yet for {self.name(gid)} to leave closed room {self.room_of.get(gid)}")
        self.send_repairs()

    def assign(self, bid, room, why):
        was_clean = bool(self.rooms.get(room, {}).get("clean"))
        try:
            self.api.call("POST", "/assign", {"booking_id": bid, "room": self.rooms[room].get("room", room)})
        except ApiError as e:
            if not was_clean and e.status in (400, 409, 422):
                self.dirty_ok = False                  # this hotel won't give a room being cleaned
                log("The hotel refused a room still being cleaned: from now on only clean rooms are given")
            log(f"Could not give {self.name(bid)} room {room}: {e}")
            return
        old = self.room_of.get(bid)
        self.room_of[bid] = room
        b = self.booking(bid)
        if why == "moved":
            log(f"Moved {self.name(bid)} from {old} to {room}")
        else:
            wait = "" if was_clean else ", being cleaned: they wait in the lobby if they come before it is ready"
            log(f"Room {room} ({self.room_type(room)}) for {self.name(bid)}: booked {b.get('room_type')}"
                + (f", comment {b.get('comment')!r}" if b.get("comment") else "")
                + (", already here" if bid in self.arrived else f", arriving {b.get('arrival_time')}") + wait)

    def send_cleaner(self, room, plan):
        try:
            self.api.call("POST", "/clean", {"room": self.rooms[room].get("room", room)})
        except ApiError as e:
            log(f"Could not clean room {room}: {e}")
            return
        self.cleaning[room] = self.clock.now
        need = next((t for n, t in plan.clean if n == room), None)
        log(f"Cleaner sent to room {room}" + (f" (needed by {hhmm(need)})" if need else
                                               f" (dirty for {self.clock.now - self.dirty_since.get(room, self.clock.now)} min)"))

    def queue_repair(self, room, urgent):
        if room and not any(j["room"] == room for j in self.repairs):
            self.repairs.append({"room": room, "urgent": urgent, "since": self.clock.now, "tries": 0})
            self.repairs.sort(key=lambda j: (not j["urgent"], j["since"]))

    def send_repairs(self):
        """One repair person, urgent jobs first. The guest stays (or waits in the lobby): no move."""
        if self.clock.now < self.repair_free_at or not self.repairs:
            return
        job = self.repairs[0]
        try:
            answer = self.api.call("POST", "/repair", {"room": self.rooms.get(job["room"], {}).get("room", job["room"])})
        except ApiError as e:
            if e.status == 409:
                self.repair_free_at = minutes(str(e).split("until")[-1]) or self.clock.now + 10
                return
            job["tries"] += 1
            if job["tries"] >= 3:
                self.repairs.pop(0)
            return
        self.repairs.pop(0)
        self.repair_free_at = minutes(answer.get("ready_at") if isinstance(answer, dict) else None) or self.clock.now + 45
        log(f"Repair person sent to room {job['room']}" + (" (urgent)" if job["urgent"] else ""))

    # ---- guest messages

    def answer_messages(self):
        pending, self.messages = self.messages, []
        for m in pending:
            self.answer(m)

    def answer(self, m):
        """Topics by keywords (11 languages), escalate money back and safety, fixed polite wording.
        Decide, reply, and only then act, so a message answered twice never acts twice."""
        text = str(m.get("text") or "")
        bid = m.get("booking_id")
        b = self.booking(bid)
        room = self.room_of.get(bid) or room_no(b.get("room"))
        topics = topics_of(text)
        escalate = bool(topics & {"refund", "safety"})
        fixing = bool(room) and (has(BROKEN, text) or {"safety", "room_problem"} <= topics)
        first = (str(b.get("guest") or "").split() or ["there"])[0]
        lines = [f"Hello {first}, thank you for your message."]
        if "safety" in topics:
            lines.append("Your safety comes first. If anyone is hurt or in danger, please call emergency "
                         "services now and move away from the danger. Our duty manager has been told and is coming.")
        if "room_problem" in topics:
            lines.append("I am sorry about the problem in your room. " + (
                "Our repair person is on the way; you are welcome to wait in our lobby meanwhile."
                if fixing else "We are looking into it now."))
        if "noise" in topics:
            lines.append("I am sorry about the noise. We will ask the guests nearby to keep it down.")
        if "late_arrival" in topics:
            lines.append("No problem, your room will be held for you, so arrive whenever you can.")
        if "early_checkin" in topics:
            lines.append("We are preparing your room now. If it is not ready when you arrive, "
                         "you are welcome to wait in our lobby.")
        if "refund" in topics:
            lines.append("I have passed your request about money back to our manager, who will contact you. "
                         "I cannot agree to it myself.")
        if "lost_property" in topics:
            lines.append("We will check with housekeeping and reception and let you know as soon as we find it.")
        if "question" in topics:
            lines.append("A member of our reception team will answer your question shortly.")
        lines.append("Kind regards, Reception")
        try:
            self.api.call("POST", "/reply", {"message_id": m.get("message_id"), "text": " ".join(lines),
                                             "topics": sorted(topics), "escalate": escalate})
        except ApiError as e:
            if e.status == 409:
                return                                 # already answered
            m["tries"] = m.get("tries", 0) + 1
            if m["tries"] < 3:
                self.messages.append(m)
            return
        log(f"Message from {self.name(bid)}: {text!r} -> topics {sorted(topics)}, escalate {escalate}")
        if fixing:
            self.queue_repair(room, urgent="safety" in topics)
        if "early_checkin" in topics and bid not in self.arrived:
            self.early[bid] = self.clock.now           # the brain plans their room from now

    # ---- reading the hotel

    def load_live(self):
        try:
            with open(LIVE_FILE) as f:
                self.live = json.load(f)
        except FileNotFoundError:
            self.live = {}
        except ValueError:
            pass

    def load_rooms(self):
        for r in as_list(self.api.call("GET", "/rooms"), "rooms"):
            n = room_no(r.get("room"))
            if n is None:
                continue
            self.rooms[n] = r
            if r.get("clean"):
                self.dirty_since.pop(n, None)
                if not r.get("cleaner_inside"):
                    self.cleaning.pop(n, None)
            else:
                self.dirty_since.setdefault(n, self.clock.now)
        for n, sent in list(self.cleaning.items()):    # a lost cleaning job never blocks a room
            if self.clock.now - sent > 60:
                del self.cleaning[n]

    def load_bookings(self):
        rows, page, pages = [], 1, 1
        while page <= pages:
            data = self.api.call("GET", f"/bookings?page={page}")
            rows += as_list(data, "bookings")
            pages = int(data.get("pages") or 1) if isinstance(data, dict) else 1
            page += 1
        for b in rows:
            bid = b.get("booking_id")
            if bid is None:
                continue
            self.report[bid] = b
            status = str(b.get("status") or "").lower()
            if has(r"cancel|checked.?out|left|no.?show|departed", status):
                self.gone.add(bid)
            elif has(r"arrived|checked.?in|staying|in.?house|waiting", status):
                self.arrived.add(bid)
            room = room_no(b.get("room"))
            if room and bid not in self.room_of and bid not in self.gone:
                self.room_of[bid] = room

    def read_events(self):
        while True:
            data = self.api.call("GET", f"/events?after={self.after}")
            events = as_list(data, "events")
            for e in events:
                eid = e.get("event_id")
                if eid is None or eid not in self.seen:
                    self.seen.add(eid)
                    self.on_event(e)
            nxt = data.get("next") if isinstance(data, dict) else None
            if nxt is not None:
                self.after = nxt
            elif events:
                self.after = events[-1].get("event_id", self.after)
            if len(events) < 50:
                return

    def on_event(self, e):
        kind, d = e.get("type"), e.get("data") or {}
        bid = d.get("booking_id")
        if kind == "booking.created":
            b = d.get("booking", d)
            self.news[b.get("booking_id")] = {**self.news.get(b.get("booking_id"), {}), **b}
            log(f"New booking: {b.get('guest')} ({b.get('room_type')}), arriving {b.get('arrival_time')}"
                + (f", comment: {b['comment']!r}" if b.get("comment") else ""))
        elif kind == "booking.changed":
            changes = d.get("changes") or d.get("changed") or {k: v for k, v in d.items() if k != "booking_id"}
            if isinstance(changes, dict):
                for k, v in changes.items():
                    if isinstance(v, dict) and ("to" in v or "new" in v):
                        v = v.get("to", v.get("new"))
                    self.news.setdefault(bid, {})[k] = v
            log(f"Booking changed for {self.name(bid)}: {changes}")
        elif kind == "booking.cancelled":
            self.gone.add(bid)
            self.room_of.pop(bid, None)
            log(f"Cancelled: {self.name(bid)}")
        elif kind == "guest.arrived":
            self.arrived.add(bid)
            room = self.room_of.get(bid)
            ready = room and self.rooms.get(room, {}).get("clean")
            log(f"Arrived: {self.name(bid)}" + (f", room {room} is ready" if ready else
                                                 f", waits in the lobby for room {room}" if room else
                                                 ", waits in the lobby: no room yet"))
        elif kind == "guest.checked_out":
            self.gone.add(bid)
            room = room_no(d.get("room")) or self.room_of.get(bid)
            self.room_of.pop(bid, None)
            if room:
                self.dirty_since[room] = minutes(e.get("occurred_at")) or self.clock.now
            log(f"Checked out: {self.name(bid)}, room {room} needs cleaning")
        elif kind == "message.received":
            self.messages.append(d)
        elif kind == "cleaning.finished":
            room = room_no(d.get("room"))
            self.cleaning.pop(room, None)
            self.dirty_since.pop(room, None)
            log(f"Room {room} is clean")
        elif kind == "repair.finished":
            self.repair_free_at = self.clock.now
            log(f"Repair finished in room {d.get('room')}")
        elif kind == "notice":
            self.on_notice(str(d.get("text") or d))

    def on_notice(self, text):
        """Rooms the notice closes are blocked at once; guests in them must be out by the time
        it gives ("before 10:00"), else by the closing time, else within 30 minutes."""
        log("=" * 70)
        log(f"NOTICE: {text}")
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(os.path.join(LOG_DIR, "notice.txt"), "a") as f:
            f.write(f"[{hhmm(self.clock.now)}] {text}\n")
        rooms = {int(r) for r in re.findall(r"\b([1-4]0[1-5])\b", text)}
        for floor in re.findall(r"floor ([1-4])\b", text, re.I):
            rooms |= {int(floor) * 100 + i for i in range(1, 6)}
        times = [minutes(t) for t in re.findall(r"\b\d{1,2}:\d{2}(?:\s*[ap]\.?m)?", text, re.I)]
        until = None
        if times and (m := re.search(r"for (one|an|a|two|three|\d+) (hours?|minutes?)", text, re.I)):
            n = {"one": 1, "an": 1, "a": 1, "two": 2, "three": 3}.get(m[1].lower()) or int(m[1])
            until = max(times) + (n * 60 if m[2].lower().startswith("hour") else n)
        out_by = None
        if m := re.search(r"(?:before|by) (\d{1,2}:\d{2})", text, re.I):
            out_by = minutes(m[1])
        elif times:
            out_by = min(times)
        out_by = out_by or self.clock.now + 30
        if rooms and has(CLOSED, text):
            for n in rooms:
                self.closed[n] = (until, out_by)
            log(f"Closed rooms {sorted(rooms)}" + (f" until {hhmm(until)}" if until else " for the day")
                + f"; guests in them must be out by {hhmm(out_by)}")
        log("Check the notice yourself: edit live.json or call the API by hand if more is needed.")
        log("=" * 70)

    def reopen_rooms(self):
        for n, (until, _) in list(self.closed.items()):
            if until is not None and self.clock.now >= until:
                del self.closed[n]
                log(f"Room {n} is open again: the notice period is over")

    def status_report(self, state):
        """Every 20 passes: the clock, the search, the adversary, and the matrix."""
        p, s = self.plan, self.plan.stats
        log(f"-- {self.clock.summary()}")
        log(f"-- plan: {len(p.assign)} rooms, {len(p.moves)} moves, {len(p.lost)} without a room; "
            f"searched {s.get('nodes', 0)} steps (moves up to {s.get('deepest_moves', 0)}"
            + ("" if s.get("finished") else ", stopped by the clock") + "); "
            f"chaos checked {s.get('chaos_checks', 0)}, cut {s.get('chaos_cuts', 0)}"
            + (f", worst case: {p.worst}" if p.worst else ""))
        lobby = [self.name(g.gid) for g in state.guests.values() if g.here and not g.staying]
        if lobby:
            log(f"-- in the lobby: {', '.join(lobby)}")
        for line in brain.matrix(state, p).splitlines():
            log("   " + line)

    def day_state(self):
        try:
            data = self.api.call("GET", "/status")
        except ApiError:
            return "waiting"
        status = str(data.get("status") or data.get("state") or "").lower() if isinstance(data, dict) else ""
        if (isinstance(data, dict) and (data.get("finished") or data.get("done") or data.get("over"))) \
                or has(r"finish|ended|over|closed|done|complete", status):
            return "finished"
        if isinstance(data, dict) and (data.get("running") is False or has(r"not.?started|waiting|idle", status)):
            return "waiting"
        return "open"

    # ---- small lookups

    def booking(self, bid):
        return {**self.report.get(bid, {}), **self.news.get(bid, {})}

    def name(self, bid):
        return self.booking(bid).get("guest") or f"booking {bid}"

    def bid_of(self, occupant):
        """occupied_by may be a booking id or a guest name."""
        s = str(occupant)
        if s in self.report or s in self.news:
            return s
        return next((b for b in self.active() if str(self.booking(b).get("guest")) == s), s)

    def active(self):
        return [b for b in set(self.report) | set(self.news) if b not in self.gone]

    def blocked(self):
        return {room_no(r) for r in self.live.get("blocked_rooms", [])} | set(self.closed)

    def room_type(self, n):
        return str(self.rooms.get(n, {}).get("type") or TYPE_BY_LAST_DIGIT.get(n % 10, "single")).lower()

    def once(self, key, text):
        if key not in self.said:
            self.said.add(key)
            log(text)


# ================================================================ LEVEL 4: THE DETAILS

# ---- the clock

class Clock:
    """Hotel time (from every API answer) and the time budget of every pass."""

    def __init__(self):
        self.hotel = None                  # "09:30"
        self.pass_no = 0
        self.t0 = time.monotonic()
        self.last = self.t0
        self.phases = {}                   # phase -> seconds in the last pass
        self.slowest = 0.0

    @property
    def now(self):
        return minutes(self.hotel) or 0

    def start_pass(self):
        self.pass_no += 1
        self.t0 = self.last = time.monotonic()
        self.phases = {}

    def mark(self, phase):
        t = time.monotonic()
        self.phases[phase] = t - self.last
        self.last = t
        self.slowest = max(self.slowest, t - self.t0)

    def elapsed(self):
        return time.monotonic() - self.t0

    def left(self):
        """Seconds left in this pass's budget (a pass should take about one second at most)."""
        return 1.0 - self.elapsed()

    def summary(self):
        parts = ", ".join(f"{k} {v:.2f}s" for k, v in self.phases.items())
        return f"clock: pass {self.pass_no} at {hhmm(self.now)}: {parts}; slowest pass so far {self.slowest:.2f}s"


# ---- guests: keywords in 11 languages
# English, Spanish, French, German, Italian, Portuguese, Hindi, Chinese, Japanese, Arabic, Russian.
# Latin-script words use word edges (\b); the others are matched as written.

def words(*groups):
    return "|".join(groups)


STEP_FREE_WORDS = words(
    r"wheelchair|step.?free|no stairs|can'?t (do|manage|climb|use) (the )?stairs|stairs are (hard|difficult)|"
    r"mobility|crutch|walking (frame|stick)|walker|accessible|bad (knee|hip|leg|back)",
    r"silla de ruedas|muletas|sin escaleras|movilidad reducida",
    r"fauteuil roulant|béquilles|sans escalier|mobilité réduite",
    r"rollstuhl|krücken|barrierefrei|keine treppen",
    r"sedia a rotelle|stampelle|senza scale|mobilità ridotta",
    r"cadeira de rodas|muletas|sem escadas|mobilidade reduzida",
    r"व्हीलचेयर|बैसाखी|सीढ़ियाँ नहीं|सीढ़ी नहीं",
    r"轮椅|輪椅|拐杖|不能爬楼梯|无障碍",
    r"車椅子|車いす|松葉杖|階段は無理|バリアフリー",
    r"كرسي متحرك|عكاز|بدون درج",
    r"инвалидн\w* коляск|костыл|без лестниц")
GROUND_FLOOR_WORDS = words(
    r"ground floor|first floor|floor 1\b",
    r"planta baja|primer piso", r"rez-de-chaussée", r"erdgeschoss", r"piano terra", r"térreo|rés-do-chão",
    r"भूतल|ग्राउंड फ्लोर", r"一楼|一層", r"1階|一階", r"الطابق الأرضي", r"первый этаж|первом этаже")
HEIGHTS_WORDS = words(
    r"(afraid|fear|scared) of heights|not too high|nothing above the second floor|vertigo",
    r"miedo a las alturas|vértigo", r"peur du vide|peur des hauteurs|vertige", r"höhenangst",
    r"paura dell'altezza|vertigini", r"medo de altura", r"ऊंचाई से डर", r"恐高", r"高所恐怖|高いところが苦手",
    r"الخوف من المرتفعات", r"боюсь высоты")
BABY_WORDS = words(
    r"\b(cot|crib|baby|infant|toddler)\b",
    r"\bbebé\b|\bcuna\b", r"\bbébé\b|\blit pour (lui|elle)\b|\blit bébé\b", r"\bbaby\b|kinderbett",
    r"\bneonato\b|\blettino\b", r"\bbebê\b|\bberço\b", r"शिशु|बच्चे के लिए", r"婴儿|宝宝|婴儿床",
    r"赤ちゃん|ベビーベッド", r"رضيع|سرير أطفال", r"младен|детская кроватка")
BIGGER_WORDS = words(
    r"(bigger|larger) (bed|room)|more (space|room)|double bed|upgrade|(is|are) (now )?(joining|coming)|joining (me|us)",
    r"cama más grande|habitación más grande|se une", r"plus grand lit|chambre plus grande|me rejoint",
    r"größeres (bett|zimmer)|kommt mit", r"letto più grande|camera più grande|si unisce",
    r"cama maior|quarto maior|vai se juntar", r"बड़ा कमरा|बड़ा बिस्तर", r"更大的(床|房间)", r"大きい(ベッド|部屋)",
    r"غرفة أكبر|سرير أكبر", r"больш\w* (кроват|номер)")
FAMILY_WORDS = words(
    r"extra bed|sofa bed|bunk|(three|four|3|4) of us|two (kids|children)|our (two|three) (kids|children)",
    r"cama extra|somos (tres|cuatro)", r"lit supplémentaire|nous sommes (trois|quatre)",
    r"zusatzbett|wir sind (drei|vier)", r"letto aggiuntivo|siamo (in )?(tre|quattro)",
    r"cama extra|somos (três|quatro)", r"अतिरिक्त बिस्तर|हम (तीन|चार)", r"加床|我们(三|四)个人",
    r"エキストラベッド|(3|4|三|四)人", r"سرير إضافي", r"дополнительн\w* кроват|нас (трое|четверо)")
HIGH_WORDS = r"high(er)? floor|top floor|upper floor|\bview\b|quiet|light sleeper|piso alto|étage élevé|obere etage|piano alto|andar alto"
LOW_WORDS = (r"low(er)? floor|near (the )?(lift|elevator|reception|entrance)|pram|pushchair|stroller|"
             r"piso bajo|étage bas|untere etage|piano basso|andar baixo")


def needs(b, child_max_floor=None):
    """What a booking needs: size, step-free, floors lo..hi, and the comment text."""
    text = str(b.get("comment") or "")
    booked = SIZE.get(str(b.get("room_type")).lower(), 1)
    kids = int(b.get("children") or 0)
    size = booked
    baby = kids > 0 or has(BABY_WORDS, text)
    if baby or has(r"\btwin|two (single )?beds", text):
        size = max(size, 2)
    if has(BIGGER_WORDS, text):
        size = min(3, booked + 1)
    if kids >= 2 or has(FAMILY_WORDS, text):
        size = 3
    step_free = bool(b.get("step_free")) or has(STEP_FREE_WORDS, text)
    lo, hi = floor_range(text)
    if has(GROUND_FLOOR_WORDS, text):
        hi = 1
    if has(HEIGHTS_WORDS, text):
        hi = min(hi, 2)
    if step_free:
        lo, hi = 1, 1
    if child_max_floor and baby:
        hi = min(hi, int(child_max_floor))
    lo = min(lo, hi)
    return size, step_free, lo, hi, text


def floor_range(text):
    lo, hi = 1, 4
    if m := re.search(r"floor (\d) or (higher|above|up)", text, re.I):
        lo = int(m[1])
    elif m := re.search(r"floor (\d) or (lower|below|down)|no higher than floor (\d)", text, re.I):
        hi = int(m[1] or m[3])
    elif m := re.search(r"(nothing|not|no higher|no rooms?) above (the )?(first|second|third|1st|2nd|3rd|floor \d)", text, re.I):
        hi = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3}.get(m[3].lower()) or int(m[3][-1])
    elif m := re.search(r"\bon (the )?floor (\d)\b", text, re.I):
        lo = hi = int(m[2])
    if has(r"(not|never|avoid|no)( on)? (the )?(ground|first) floor|not floor 1", text):
        lo = max(lo, 2)
    if has(r"top floor", text):
        lo = 4
    return lo, hi


TOPICS = {
    "safety": words(
        r"\bfire\b|smoke|burning|\bgas\b|spark|electric shock|shocked|(exposed|bare|live) wires?|injur|\bhurt|"
        r"bleed|blood|\bfell\b|\bfall(en)?\b|slipp|unconscious|faint|emergency|ambulance|can'?t breathe|"
        r"chest pain|allergic reaction|anaphyla|broken glass|flood|carbon monoxide|danger|unsafe|threat|attack",
        r"fuego|humo|herid|sangr|peligro|emergencia|incendio|se ha caído|chispas|olor a gas",
        r"\bfeu\b|fumée|blessé|\bsang\b|danger|urgence|incendie|tombée?\b|étincelles|odeur de gaz",
        r"feuer|rauch|verletzt|\bblut\b|gefahr|notfall|\bbrand\b|gestürzt|funken|gasgeruch",
        r"fuoco|fumo|ferit|sangue|pericolo|emergenza|caduto|scintille|odore di gas",
        r"fogo|fumaça|ferid|perigo|emergência|incêndio|faíscas|cheiro de gás",
        r"आग|धुआं|धुआँ|खून|चोट|खतरा|आपातकाल|गैस की गंध|चिंगारी",
        r"着火|火灾|起火|冒烟|烟雾|烟味|受伤|流血|危险|紧急|煤气|燃气|火花",
        r"火事|煙が|けが|怪我|出血|危険|緊急|ガスの臭い|火花",
        r"حريق|دخان|إصابة|نزيف|دم|خطر|طوارئ|رائحة غاز|شرار",
        r"пожар|дым|ранен|кровь|опасн|срочно|запах газа|искр"),
    "room_problem": words(
        r"broken|not working|(does|is)n'?t working|doesn'?t work|won'?t (work|open|close|lock|turn|flush|drain)|"
        r"stopped working|leak|drip|no hot water|blocked|clogged|faulty|cracked|damaged|flicker|no power|"
        r"mou?ld|smells?|dirty|stain|bed ?bugs?|cockroach|mice|too (cold|hot)|freezing|smok(e|ing)|burning smell|spark",
        r"no funciona|\brot[oa]\b|averiad|gotea|\bfuga\b|no hay agua caliente|atascad",
        r"ne (marche|fonctionne) pas|cassée?\b|en panne|fuite|pas d'eau chaude|bouché",
        r"funktioniert nicht|kaputt|defekt|undicht|tropft|kein warmes wasser|verstopft",
        r"non funziona|guast|niente acqua calda|intasat|perde acqua",
        r"não funciona|quebrad|avariad|vazamento|sem água quente|entupid",
        r"काम नहीं|खराब|टूट|लीक|गर्म पानी नहीं|बंद हो गया",
        r"坏了|不工作|不能用|漏水|没有热水|堵了|堵塞",
        r"壊れ|動かない|使えない|水漏れ|お湯が出ない|詰まっ",
        r"معطل|لا يعمل|تسرب|لا يوجد ماء ساخن|مسدود",
        r"не работает|сломал|протека|нет горячей воды|засор"),
    "noise": words(
        r"noise|noisy|\bloud|music|party|shout|scream|\bbang|snor|drilling|can'?t sleep",
        r"ruido|gritando|música alta|fiesta", r"bruit|bruyant|musique forte", r"lärm|\blaut\b|schreien",
        r"rumor|musica alta|urlano", r"barulho|ruído", r"शोर|आवाज़", r"吵|噪音", r"うるさい|騒音",
        r"ضوضاء|إزعاج", r"шум|громк"),
    "late_arrival": words(
        r"\blate\b|delay|running behind|missed (my|our|the) (flight|train|bus)|stuck in traffic|after midnight",
        r"\btarde\b|retras", r"en retard", r"verspät|\bspät\b", r"in ritardo", r"atrasad|atraso",
        r"देर|विलंब", r"晚到|迟到|延误|晚点", r"遅れ|遅く(なり|着)", r"متأخر|تأخير", r"опазд|задерж"),
    "early_checkin": words(
        r"\bearly\b|before (check.?in|noon|midday)|in the morning|already in town",
        r"temprano", r"\btôt\b|en avance", r"\bfrüh", r"in anticipo", r"\bcedo\b",
        r"जल्दी", r"提前|早点", r"早め|早く", r"مبكر", r"рано|пораньше"),
    "refund": words(
        r"refund|money back|compensat|reimburs|charge ?back|discount|overcharg|charged twice|want (my|our) money",
        r"reembolso|devoluci|devolver el dinero|compensaci", r"rembours", r"erstattung|geld zurück|entschädigung",
        r"rimborso|risarcimento", r"devolução|dinheiro de volta|compensação", r"रिफंड|पैसे वापस|धनवापसी",
        r"退款|赔偿|退钱", r"返金|補償", r"استرداد|تعويض", r"возврат|компенсац|верните деньги"),
    "lost_property": words(
        r"\blost\b|left (my|our|a|behind)|forgot|missing|can'?t find|cannot find",
        r"perdí|olvidé|he perdido|dejé", r"\bperdu|oublié", r"verloren|vergessen|liegen lassen",
        r"\bperso\b|dimenticat", r"\bperdi\b|esqueci|deixei", r"खो गया|भूल गया|भूल गई", r"丢了|忘了|遗失",
        r"なくし|忘れ", r"فقدت|نسيت", r"потерял|забыл"),
}
QUESTION = words(
    r"what time|when (is|does|do)|where (is|are|can)|how (much|do|can|long|far)|is there|are there|do you have",
    r"¿|a qué hora|dónde", r"à quelle heure|où (est|sont)", r"wann|wo (ist|sind)", r"a che ora|dove",
    r"que horas|onde", r"कब|कहाँ|क्या", r"几点|在哪|吗[？?]", r"何時|どこ|ですか", r"متى|أين", r"во сколько|где")
BROKEN = TOPICS["room_problem"]
CLOSED = (r"out of (service|order|use)|closed|do not use|don'?t use|unusable|unsafe|leak|flood|no power|"
          r"power cut|outage|evacuat|must be empty|move (the |all )?guests|can'?t be used|cannot be used|inspection")


def topics_of(text):
    found = {t for t, pattern in TOPICS.items() if has(pattern, text)}
    if has(QUESTION, text) or not found:
        found.add("question")
    return found


# ---- time, text and the API

def minutes(value):
    s = str(value or "").lower()
    if has(r"\b(noon|midday)\b", s):
        return 12 * 60
    m = re.search(r"(\d{1,2})(?:[:.](\d{2}))?\s*([ap])\.?m\b", s) or re.search(r"(\d{1,2})[:.](\d{2})", s)
    if not m:
        return None
    hour, mins = int(m[1]), int(m[2] or 0)
    if len(m.groups()) == 3:
        hour = hour % 12 + (12 if m[3] == "p" else 0)
    return hour * 60 + mins


def hhmm(mins):
    return "--:--" if mins is None else f"{mins // 60:02d}:{mins % 60:02d}"


def has(pattern, text):
    return re.search(pattern, str(text), re.I) is not None


def as_list(data, key):
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        if isinstance(data.get(key), list):
            return data[key]
        return next((v for v in data.values() if isinstance(v, list)), [])
    return []


def room_no(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


log_file = None
log_clock = None


def log_open():
    global log_file
    os.makedirs(LOG_DIR, exist_ok=True)
    log_file = os.path.join(LOG_DIR, time.strftime("run_%Y-%m-%d_%H%M.txt"))


def log(text):
    line = f"[{hhmm(minutes(log_clock.hotel)) if log_clock else '--:--'}] {text}"
    print(line, flush=True)
    if log_file:
        with open(log_file, "a") as f:
            f.write(line + "\n")


class ApiError(Exception):
    def __init__(self, status, text):
        super().__init__(f"{status} {text}")
        self.status = status


class Api:
    """Every request: key in the header, at most 4 a second, retries on 429 and 5xx."""

    def __init__(self):
        self.last = 0.0
        self.clock = None

    def call(self, method, path, body=None):
        problem = ""
        for attempt in range(4):
            time.sleep(max(0.0, self.last + SEND_GAP - time.monotonic()))
            self.last = time.monotonic()
            request = urllib.request.Request(BASE + path, method=method,
                                             data=None if body is None else json.dumps(body).encode(),
                                             headers={"Authorization": f"Bearer {KEY}",
                                                      "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(request, timeout=10) as res:
                    data = json.loads(res.read().decode() or "{}")
            except urllib.error.HTTPError as e:
                text = e.read().decode(errors="replace")[:200]
                if e.code != 429 and e.code < 500:
                    raise ApiError(e.code, text)
                problem = f"{e.code} {text}"
            except (OSError, ValueError) as e:
                problem = str(e)
            else:
                if isinstance(data, dict) and data.get("hotel_time") and self.clock:
                    self.clock.hotel = data["hotel_time"]
                return data
            log(f"  {method} {path} failed ({problem.strip()}), trying again")
            time.sleep(0.5 * 2 ** attempt)
        raise ApiError(0, f"{method} {path} kept failing: {problem}")


def main():
    global log_clock
    if not KEY:
        sys.exit(f"No hotel key. Save the key from the test page in:\n    {HOTEL_KEY_FILE}\nor set HOTEL_KEY.")
    print(f"Hotel key: read ({len(KEY)} characters). Version 3: search + alpha-beta, keywords only.", flush=True)
    api = Api()
    if len(sys.argv) > 2:
        api.clock = Clock()
        body = json.loads(sys.argv[3]) if len(sys.argv) > 3 else None
        print(json.dumps(api.call(sys.argv[1].upper(), sys.argv[2], body), indent=2))
        return
    hotel = Hotel(api)
    log_clock = hotel.clock
    hotel.run()


if __name__ == "__main__":
    main()
