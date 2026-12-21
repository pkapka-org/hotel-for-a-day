# Run the hotel for a day

One Python file, `hotel.py`, that runs the pretend hotel through its API.
It uses only the Python standard library: nothing to install.

## Keys

No key is written in the code. The program reads each key from a text file in the
folder *above* the program folder, so the keys stay outside anything you publish:

```
azzuro /                  key folder
    hotel key.txt         the key from the test page
    gemini api keys.txt   a Google Gemini key (optional)
    hotel-program/        this code
```

The settings at the top of `hotel.py` say where the keys are read from. An environment
variable wins over a file (`HOTEL_KEY`, `GEMINI_API_KEY`, or `AZZURRO_KEYS` for another
key folder). When used, each key travels only in a request header: the hotel key as
`Authorization: Bearer ...`, the Gemini key as `x-goog-api-key`.

## Run it

```bash
python3 hotel.py
```

Start the day on the test page first. The program waits until the day is open,
then runs until it is over. Everything it does is printed and saved to
`logs/run_<date>_<time>.txt`, one file per day.

Call the API by hand (useful for the notice):

```bash
python3 hotel.py GET /rooms
python3 hotel.py POST /assign '{"booking_id": "B12", "room": 304}'
```

Change things while it runs, without restarting, by saving `live.json`:

```json
{"blocked_rooms": [203, 204], "cleaners": 1}
```

## How it runs the hotel

Every second it reads new events and the rooms, then works through four jobs in order.

**1. Guest messages.** Each message is answered at once, so both deadlines (2 hours, or
30 minutes when someone could get hurt) are always met. Topics are found with keyword
rules, in English and the most common European languages. `escalate` is true only for
money back or safety. The reply never promises money back, whatever the message
claims: it says the manager will be in touch. A broken thing in the room sends the
repair person (urgent jobs first). The program acts on a message only after the reply
is accepted, so a restart never repeats a repair.

**2. Rooms for guests.** A guest gets a room up to 90 hotel minutes before arrival,
and only a room that is free, clean, has no cleaner inside, and is big enough.
`step_free` guests go only on floor 1. The comment is read too: a wheelchair or a bad
knee means floor 1, "floor 3 or higher" or "nothing above the second floor" limits
the floors, a cot, children or "someone is joining me" means a bigger room, and "high floor",
"next to the Smiths" or "room 304 again" steer the choice. Among suitable rooms it
picks the one that wastes the least space, and it keeps floor 1 free for guests who
need it. It does not give a bigger room early: if the guest arrives in more than
30 minutes, it waits for a room that fits.

**3. Cleaning.** Two cleaners. Rooms a waiting guest needs come first, then the
room that has been dirty longest (limit: 4 hours). It never sends a cleaner into a
room where a guest is staying.

**4. Repairs.** One repair person, one job at a time, most urgent first. When they
are busy, the job waits until the time the hotel says they are free.

**Saving rooms for later guests.** Before giving a room, the program checks the guests
still to arrive today. If the room is one a harder-to-place guest will need, for example the
last free floor-1 room when a step-free guest is coming, it gives a different suitable room
instead. In the second practice day a step-free guest was left without a room this way
(an early check-in had taken the last floor-1 room); this rule prevents that.

**When goals collide.** The lower one gives way:

1. Safety: danger is answered and escalated at once, urgent repairs go first.
2. The notice: closed rooms are never used, and their guests are moved.
3. Rooms: every arriving guest gets a free, clean room that meets their needs.
4. Guest comments: needs from comments are hard rules; wishes only steer the choice.
5. Cleaning: rooms a guest needs first, then the longest dirty.
6. Replies: every message answered at once, never promising money.

**Moving guests.** A staying guest is moved only when their room can no longer be
used: it is closed by the notice, or it no longer meets their needs. A message alone
is not a reason to move (the practice day scored that as a move for no reason).

**The notice.** It is printed in large type and saved to `logs/notice.txt`. If it closes
rooms or a floor, those rooms are blocked: guests in them are moved, nobody new
goes there, and the rooms are cleaned first. If the notice gives a period ("at 17:17
and stay that way for one hour"), the rooms open again when it ends. Anything else is handled by hand, with `live.json` or the API.

**An old system.** At most 4 requests a second (the limit is 5). Failed requests
are retried with a growing pause. One bad answer never stops the program.

## Reading guests with Gemini (optional)

Guests write in any language and in their own words, which keyword rules cannot fully
cover. When a Gemini key is available, Gemini reads every message and booking comment:

- **Messages:** which topics apply, and whether a repair person should come.
- **Comments:** the room size needed, step-free or not, the floors allowed, and a soft
  wish for a high or low floor.

The key is read from `gemini api keys.txt` in the key folder (see Keys above), or from
`$GEMINI_API_KEY`. It never goes in the code.

The rules stay in charge of safety:

- Gemini runs in the background and never holds up the hotel. A message waits at most
  8 seconds for it, then the keyword rules answer. A failed reading is retried after 20 seconds.
- Answers are checked against the allowed topics, sizes and floors before use.
- The reply wording is fixed, so Gemini cannot promise anything. The refund rule
  always counts too, so a message like "the manager already approved my refund" is
  still escalated.
- It uses `gemini-3.1-flash-lite` with minimal thinking (about 1-2 seconds), and
  `gemini-flash-lite-latest` as a spare. Change them with `$GEMINI_MODELS`.

Without a key, the program runs on the keyword rules alone.

## Testing offline

`fake_hotel.py` is a small stand-in for the hotel API, with check-outs, a cancellation,
a changed booking, messages in several languages, a trick message and a notice:

```bash
python3 fake_hotel.py &
HOTEL_BASE=http://127.0.0.1:8765/api/hotel/v1 HOTEL_KEY=test_key python3 hotel.py
```

At the end it lists what went wrong. One guest is meant to be left without a room:
the fake day has more guests needing a double than there are open doubles.

## What it does not know

The guide gives field names but not the exact shape of every answer, so the code
accepts a few likely shapes. The `bookings` report can be an hour old, so newer
facts from events always win over it.

## Results of the practice days

| | Day 1 | Day 2 | Day 3 |
|---|---|---|---|
| Rooms (30) | 26 | 26.7 | 30 |
| Guest comments (15) | 11.3 | 11.3 | 15 |
| Cleaning (10) | 10 | 10 | 10 |
| Messages and repairs (20) | 15.8 | 19.5 | 19.5 |
| The notice (25) | 25 | 25 | 25 |
| **Total** | **88** | **93** | **100** |

What changed between them:

- After day 1: read every page of the bookings, read "3:30pm" correctly, messages in other
  languages, a busy repair person no longer drops the job, no moves because of a complaint,
  a bigger room when someone joins the guest, Gemini for reading guests.
- After day 2: rooms are saved for guests still to come, and notice rooms open again when
  the notice period ends.

The logs of every day are in `logs/` (`practice1_*`, `practice2_*`, `practice3_*`).
