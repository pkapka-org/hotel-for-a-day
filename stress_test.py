"""stress_test.py: run hotel.py (v1), hotel_v2.py (v2) and hotel_v3.py (v3) through every fake-hotel stress day.

    python3 stress_test.py                 every day, both versions, 3 rounds (about 5 minutes)
    python3 stress_test.py crunch chaos    only some days
    python3 stress_test.py --summary       rebuild summary.md from the saved logs
    ROUNDS=1 python3 stress_test.py        one round

The fake hotel's timing and its random failures make the same day go a little differently each
time, so every day is played several times per version and the table shows averages.

Each run gets its own copy of the code in a temporary folder and its own fake hotel on its own
port, with the test key, Gemini off (keyword rules only, so runs are repeatable and cost nothing)
and no live.json. The program's log and the fake hotel's verdict are saved together in
logs/stress/<day>_<version>_<round>.txt, and a table of results in logs/stress/summary.md.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "logs", "stress")
DAYS = ["standard", "crunch", "closures", "late_rush", "flaky", "repair_rush", "chaos"]
VERSIONS = {"v1": "hotel.py", "v2": "hotel_v2.py", "v3": "hotel_v3.py"}
CODE = ["hotel.py", "hotel_v2.py", "planner.py", "forecast.py", "forecast.json", "fake_hotel.py",
        "hotel_v3.py", "brain.py", "bias.json"]


def start(day, version, port, rnd):
    folder = tempfile.mkdtemp(prefix=f"stress_{day}_{version}_")
    for name in CODE:
        if os.path.exists(os.path.join(HERE, name)):
            shutil.copy(os.path.join(HERE, name), folder)
    env = {**os.environ, "FAKE_DAY": day, "FAKE_PORT": str(port),
           "HOTEL_BASE": f"http://127.0.0.1:{port}/api/hotel/v1", "HOTEL_KEY": "test_key",
           "GEMINI_API_KEY": "", "GEMINI_KEY_FILE": os.devnull, "AZZURRO_KEYS": folder}
    fake = subprocess.Popen([sys.executable, "-I", "fake_hotel.py"], cwd=folder, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    time.sleep(0.5)
    prog = subprocess.Popen([sys.executable, VERSIONS[version]], cwd=folder, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    return {"day": day, "version": version, "round": rnd, "folder": folder, "fake": fake, "prog": prog}


def finish(run):
    verdict = run["fake"].communicate()[0]
    try:
        run["prog"].wait(timeout=20)
    except subprocess.TimeoutExpired:
        run["prog"].kill()
    errors = run["prog"].stderr.read() if run["prog"].stderr else ""
    logs = sorted(os.listdir(os.path.join(run["folder"], "logs"))) if os.path.isdir(os.path.join(run["folder"], "logs")) else []
    program_log = "".join(open(os.path.join(run["folder"], "logs", f)).read() for f in logs if f.startswith("run_"))
    path = os.path.join(OUT, f"{run['day']}_{run['version']}_{run['round']}.txt")
    with open(path, "w") as f:
        f.write(f"# {VERSIONS[run['version']]} on the fake hotel's '{run['day']}' day, round {run['round']}\n\n")
        f.write("== THE PROGRAM'S LOG ==\n" + program_log)
        if errors.strip():
            f.write("\n== PROGRAM ERRORS ==\n" + errors)
        f.write("\n" + verdict)
    shutil.rmtree(run["folder"], ignore_errors=True)


def read_run(path):
    """One saved run: its day, version and round from the file name; the score from its end."""
    m = re.match(r"(.+)_(v\d)_(\d+)\.txt$", os.path.basename(path))
    text = open(path).read()
    score = re.search(r"guests_left_without_room=(\d+) moves=(\d+) problems=(\d+) ?(.*)", text)
    left, moves, problems, who = score.groups() if score else ("?", "?", "?", "no score: see log")
    plist = text.split("== PROBLEMS ==")[-1].split("== WHERE")[0].strip() if "== PROBLEMS ==" in text else ""
    return {"day": m[1], "version": m[2], "round": int(m[3]), "left": left, "moves": moves,
            "problems": problems, "who": who.strip("() "), "plist": plist,
            "crashed": "== PROGRAM ERRORS ==" in text}


def summarize(days):
    """Build logs/stress/summary.md from the saved runs (so it can always be rebuilt from them)."""
    results = sorted((read_run(os.path.join(OUT, f)) for f in os.listdir(OUT)
                      if re.match(r".+_v\d_\d+\.txt$", f)), key=lambda r: (r["round"], r["day"], r["version"]))
    results = [r for r in results if r["day"] in days]
    rounds = max((r["round"] for r in results), default=0)
    lines = ["# Stress test: hotel.py (v1), hotel_v2.py (v2), hotel_v3.py (v3) on the fake hotel", "",
             f"Every day was played {rounds} times per version, with Gemini off (keyword rules only).",
             "The fake hotel's timing and random failures vary between rounds, so the table shows",
             "averages, with each round's result in brackets. Full logs: one file per day, version and round.", "",
             "| Day | Version | Guests left without a room | Moves | Problems | Guests lost (times) |",
             "|---|---|---|---|---|---|"]
    for day in days:
        for v in VERSIONS:
            rs = [r for r in results if r["day"] == day and r["version"] == v]
            def avg(k):
                vals = [int(r[k]) for r in rs if r[k] != "?"]
                return f"{sum(vals) / len(vals):.1f} ({', '.join(map(str, vals))})" if vals else "?"
            lost = {}
            for r in rs:
                for name in filter(None, (x.strip() for x in r["who"].split(","))):
                    lost[name] = lost.get(name, 0) + 1
            often = ", ".join(f"{n} ×{c}" for n, c in sorted(lost.items(), key=lambda x: (-x[1], x[0])))
            crashed = " (crashed)" if any(r["crashed"] for r in rs) else ""
            lines.append(f"| {day} | {v} | {avg('left')} | {avg('moves')} | {avg('problems')}{crashed} | {often} |")
    lines += ["", "## Problems the fake hotel reported, by run", ""]
    for r in results:
        if r["plist"] and r["plist"] != "none":
            lines.append(f"**{r['day']}, {r['version']}, round {r['round']}:**")
            lines += [f"- {p}" for p in r["plist"].splitlines()]
            lines.append("")
    with open(os.path.join(OUT, "summary.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines[:8 + 2 * len(days)]))


def main():
    days = [d for d in sys.argv[1:] if d != "--summary"] or DAYS
    os.makedirs(OUT, exist_ok=True)
    if "--summary" not in sys.argv:             # --summary: only rebuild the table from saved runs
        rounds = int(os.environ.get("ROUNDS", 3))
        for old in os.listdir(OUT):
            m = re.match(r"(.+)_v\d_\d+\.txt$", old)
            if m and m[1] in days:
                os.remove(os.path.join(OUT, old))
        for rnd in range(1, rounds + 1):
            pairs = [(d, v) for d in days for v in VERSIONS]
            print(f"Round {rnd} of {rounds}: {len(pairs)} hotel days in parallel (72 s each)...", flush=True)
            runs = [start(day, v, 8800 + i, rnd) for i, (day, v) in enumerate(pairs)]
            for r in runs:
                finish(r)
    summarize(days)


if __name__ == "__main__":
    main()
