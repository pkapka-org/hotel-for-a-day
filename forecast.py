"""forecast.py: learn from past days how many spare rooms to keep empty.

    python3 forecast.py          learn from logs/*.txt, print the table, write forecast.json

Some rooms are hard to find at short notice: floor 1 (the only rooms a step-free guest can
use) and family rooms (the only ones that sleep three). Bookings keep arriving during the day,
so a few of those rooms are worth keeping empty and clean, but only while more such bookings
are still likely.

The model is deliberately small, because there are only a few days of data. For each kind of
room and each half hour of the day it estimates how many more bookings of that kind will still
appear, as a Poisson rate averaged over the days seen, with a small prior (a Gamma-Poisson
average) so one quiet day doesn't drive the rate to zero. The number of rooms to keep spare is
the smallest r for which P(more than r such bookings still to come) <= RISK. As the day goes on
the rate falls, and the spare rooms are released one by one.
"""
import glob
import json
import math
import os
import re
import sys

from hotel import STEP_FREE_WORDS, has

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_FILE = os.path.join(HERE, "forecast.json")
RISK = 0.3              # accept a 30% chance that the spare rooms are not enough
PRIOR_PER_DAY = 0.5     # before seeing data: half a booking of each kind per day
PRIOR_DAYS = 1.0        # ... worth one day of data
MAX_SPARE = 2
DAY_START, DAY_END = 6 * 60, 22 * 60
KINDS = {
    "floor 1": lambda rtype, comment: has(STEP_FREE_WORDS, comment),
    "family": lambda rtype, comment: rtype == "family",
}
NEW_BOOKING = re.compile(r"^\[(\d\d):(\d\d)\] New booking: (.+?) \((\w+)\)(?:, arriving [^,]*)?(?:, comment: (.*))?$")
NAMES = re.compile(r"(?:New booking|Arrived|Cancelled|Checked out|Message from): ([A-Z][\w'-]+ [A-Z][\w'-]+)"
                   r"|for ([A-Z][\w'-]+ [A-Z][\w'-]+):")


def hhmm(m):
    return f"{m // 60:02d}:{m % 60:02d}"


def read_days(paths):
    """Group log files into days (several files can log the same day) and collect the bookings
    made during each day: name -> (minute it was made, room type, comment)."""
    files = []
    for p in paths:
        with open(p, errors="replace") as f:
            lines = f.read().splitlines()
        names = {a or b for line in lines for a, b in NAMES.findall(line)}
        late = {}
        for line in lines:
            if m := NEW_BOOKING.match(line):
                made = int(m[1]) * 60 + int(m[2])
                name = m[3]
                if name not in late or made < late[name][0]:
                    late[name] = (made, m[4].lower(), (m[5] or "").strip("'\""))
        if names:
            files.append((names, late))
    days = []                       # files that share most guest names are the same day
    for names, late in files:
        for day in days:
            if len(names & day[0]) >= 0.5 * min(len(names), len(day[0])):
                day[0] |= names
                for name, row in late.items():
                    if name not in day[1] or row[0] < day[1][name][0]:
                        day[1][name] = row
                break
        else:
            days.append([set(names), dict(late)])
    return [late for _, late in days]


def learn(paths):
    """The model: for each kind and half hour, the expected number of bookings still to come."""
    days = read_days(paths)
    rates = {}
    for kind, is_kind in KINDS.items():
        rates[kind] = {}
        for t in range(DAY_START, DAY_END + 1, 30):
            later = sum(1 for day in days for made, rtype, comment in day.values()
                        if made > t and is_kind(rtype, comment))
            rest = (DAY_END - t) / (DAY_END - DAY_START)
            rates[kind][hhmm(t)] = round((later + PRIOR_PER_DAY * rest) / (len(days) + PRIOR_DAYS), 3)
    return {"days": len(days), "risk": RISK, "rates": rates}


def spare_for(rate):
    """Smallest r with P(Poisson(rate) > r) <= RISK, capped at MAX_SPARE."""
    r, p, cdf = 0, math.exp(-rate), math.exp(-rate)
    while 1 - cdf > RISK and r < MAX_SPARE:
        r += 1
        p *= rate / r
        cdf += p
    return r


class Forecast:
    def __init__(self, model):
        self.model = model

    @classmethod
    def load(cls):
        """forecast.json if it exists, else learn from logs/ now, else keep nothing spare."""
        try:
            with open(MODEL_FILE) as f:
                return cls(json.load(f))
        except (OSError, ValueError):
            paths = glob.glob(os.path.join(HERE, "logs", "*.txt"))
            return cls(learn(paths) if paths else {"days": 0, "risk": RISK, "rates": {}})

    def spare(self, now):
        """How many rooms of each kind to keep spare at hotel minute `now`."""
        out = {}
        for kind, table in self.model.get("rates", {}).items():
            slot = hhmm(min(DAY_END, max(DAY_START, now // 30 * 30)))
            out[kind] = spare_for(table.get(slot, 0.0))
        return out


if __name__ == "__main__":
    paths = sys.argv[1:] or sorted(glob.glob(os.path.join(HERE, "logs", "*.txt")))
    model = learn(paths)
    with open(MODEL_FILE, "w") as f:
        json.dump(model, f, indent=1)
    print(f"Learned from {model['days']} days in {len(paths)} log files. Risk accepted: {RISK:.0%}.")
    print("time   " + "".join(f"{k + ': rate, spare':>24}" for k in KINDS))
    for t in range(DAY_START, DAY_END + 1, 120):
        s = hhmm(t)
        print(s + "  " + "".join(f"{model['rates'][k][s]:>18.2f}{spare_for(model['rates'][k][s]):>6}" for k in KINDS))
    print(f"Saved {os.path.basename(MODEL_FILE)}")
