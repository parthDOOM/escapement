"""Every stock playground scenario, run once at build time, so the page has its waveforms before
Python has loaded in the browser.

    python site/tools/runs.py

Writes site/public/data/runs/index.json (the scenarios) and one <id>.json per scenario,
in exactly the form the in-browser playground returns, plus the firmware source; and
site/public/data/learn/ the same for "record it, speak it": each sample recording learned,
its new message built, certified and sent on the simulator; and site/public/data/late/ for
"make it late": each trick run and audited, refused or on time as the page says; and
site/public/data/stop/ for "when the program stops": three programs, each stopped, crashed
and replaced at 48 points, with an understudy and without. It stops if a pair's pins
differ from the undisturbed run on any tick. site/public/data/stopat/ has one stop of every stock
program of the playground, held to the same. site/public/data/try/ has the first run of
every template of "try a peripheral", which has to see all that its project expects.
"""
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

SITE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SITE.parent / "sw"), str(SITE / "py")]

import escplay  # noqa: E402
import lateplay  # noqa: E402
import learnplay  # noqa: E402
import stopat  # noqa: E402
import stopplay  # noqa: E402
import tryplay  # noqa: E402
from escapement import TEMPLATES  # noqa: E402
from escapement.listing import rows  # noqa: E402
from revision import revision  # noqa: E402

OUT = SITE / "public" / "data" / "runs"
LEARN = SITE / "public" / "data" / "learn"
LATE = SITE / "public" / "data" / "late"
STOP = SITE / "public" / "data" / "stop"
STOPAT = SITE / "public" / "data" / "stopat"
TRY = SITE / "public" / "data" / "try"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    index = json.loads(escplay.scenarios())
    for s in index:
        src = escplay.source_of(s["id"])
        r = json.loads(escplay.run(src, s["id"], "{}"))
        if not r["ok"] or r["fault"] or r["errors"]:
            raise SystemExit(f"{s['id']}: {r.get('error') or r['fault'] or r['errors']}")
        active = {ctx["ctx"] for ctx in r["contexts"]}
        checked = {cert["ctx"] for cert in r["certs"] if cert["status"] == "CHECKED"}
        if not checked or active != checked or any(cert["status"] != "CHECKED" for cert in r["certs"]):
            raise SystemExit(f"{s['id']}: every enabled context needs a CHECKED certificate: {r['certs']}")
        r["source"] = src
        (OUT / f"{s['id']}.json").write_text(json.dumps(r, separators=(",", ":")), newline="\n")
        print(f"{s['id']:8s} {r['result']}")
    (OUT / "index.json").write_text(json.dumps(index, separators=(",", ":")), newline="\n")
    LEARN.mkdir(parents=True, exist_ok=True)
    for s in learnplay.SAMPLES:
        r = json.loads(learnplay.learn(s["id"], s["pin"], s["send"]))
        if not r["ok"] or not r["sent_ok"] or r["cert"]["status"] != "CHECKED":
            raise SystemExit(f"learn {s['id']}: {r.get('error') or r}")
        (LEARN / f"{s['id']}.json").write_text(json.dumps(r, separators=(",", ":")), newline="\n")
        print(f"learn {s['id']:7s} {r['coding']}, sent {' '.join(r['words'])}")
    (LEARN / "index.json").write_text(learnplay.samples(), newline="\n")
    LATE.mkdir(parents=True, exist_ok=True)
    for a in lateplay.ATTEMPTS:
        r = json.loads(lateplay.attempt(a["source"]))
        if not r["ok"] or lateplay.verdict(r) != a["expect"]:
            raise SystemExit(f"late {a['id']}: {r.get('error') or lateplay.verdict(r)}")
        r["source"] = a["source"]
        (LATE / f"{a['id']}.json").write_text(json.dumps(r, separators=(",", ":")), newline="\n")
        print(f"late  {a['id']:7s} {lateplay.verdict(r)}, {r['audit']['due_drives']} audited DRIVE events due")
    (LATE / "index.json").write_text(lateplay.attempts(), newline="\n")


def tries():
    TRY.mkdir(parents=True, exist_ok=True)
    rev = revision()
    for t in TEMPLATES:
        r = json.loads(tryplay.run(json.dumps(json.loads(tryplay.new(t))["files"])))
        if not r["ok"] or r["report"]["peer"]["status"] != "PASS" or r["report"]["timing"]["status"] != "CHECKED":
            raise SystemExit(f"try {t}: {r.get('problem') or r['report']['peer']}")
        (TRY / f"{t}.json").write_text(json.dumps({**r, **rev}, separators=(",", ":")), encoding="utf-8", newline="\n")
        print(f"try   {t}: {len(r['steps'])} steps as expected")
    keep = ("id", "title", "role", "summary", "boards")
    (TRY / "index.json").write_text(json.dumps([{k: r[k] for k in keep} for r in rows()], separators=(",", ":")), encoding="utf-8", newline="\n")


def stops():
    STOP.mkdir(parents=True, exist_ok=True)
    STOPAT.mkdir(parents=True, exist_ok=True)
    rev = revision()
    with ProcessPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
        for pid in stopplay.PROGRAMS:
            d = stopplay.everything(pid, lambda f, jobs: pool.map(f, jobs, chunksize=6))
            if bad := stopplay.wrong(d):
                raise SystemExit("\n".join(bad[:5]))
            (STOP / f"{pid}.json").write_text(stopplay.dump({**d, **rev}), encoding="utf-8", newline="\n")
            lost = {a: sum(not r["one_ok"] for r in rs) for a, rs in d["runs"].items()}
            print(f"stop  {pid:7s} {sum(map(len, d['runs'].values()))} takeovers, 0 ticks differ; alone it lost {lost}")
        ids = sorted(escplay.BY_ID, key=lambda sid: sid != "usb")        # the longest first
        for sid, d in zip(ids, pool.map(stopat.stock, ids)):
            if d["ok"] and (d["pair"]["differ"] or not d["pair"]["ok"] or d["one"]["ok"]):
                raise SystemExit(f"stopat {sid}: {d['pair']} {d['one']}")
            (STOPAT / f"{sid}.json").write_text(stopplay.dump({**d, **rev}), encoding="utf-8", newline="\n")
            print(f"stopat {sid:8s} " + (f"tick {d['at']}: 0 ticks differ; alone: {d['one']['result']}" if d["ok"]
                                         else d["why"]))


if __name__ == "__main__":
    if sys.argv[1:] != ["stop"]:                     # "stop": that figure alone
        main()
        tries()
    stops()
