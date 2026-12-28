"""Reminder alarm for the live watchdog (DEC-042): a replay of the recorded live missions.

  python -P -E research/watchdog/reminder_replay.py

DEC-041's watchdog alarms when the score is above the threshold on two consecutive steps. After an alarm it fires again
only once the score has been at or below the threshold on some step and REARM_STEPS steps have passed. So a robot that
stays in trouble after the operator's Continue keeps a high score and gets no second alarm (EVAL-072: mission
m-98872593 ran its last 26 steps in trouble with no alarm).

The reminder (DEC-042; fixed before this replay was first run, EVAL-073): after an alarm, if the score is above the
threshold on each of the next REMIND_STEPS steps, a reminder fires; the count restarts after each reminder; a step at
or below the threshold ends the count, and DEC-041's re-arm rule applies as before (a reminder counts as the latest
alarm for its 5-step gap).

Missions (logs local, git-ignored): the 12 round-2 live test missions (runs/live2/, EVAL-070) and the 2 live
demonstration missions (runs/m-98872593, runs/m-6d9ad92f, EVAL-072). Scores come from the backend's own watchdog fed
each log step by step, as in export_monitor.py. Checks: the script's copy of the rule must give the backend's alarms
and reminders and, with reminders off, its DEC-041 alarms (EVAL-074); and for the demonstration missions the alarms in
their reports. Every alarm and reminder is taken as answered with Continue. As live, a mission's final step is not
scored. Labels: the step table's trouble episodes (labels.py, DEC-037). A reminder on a step outside a trouble episode
counts as false. Intervals other than REMIND_STEPS are exploratory.

Writes results/reminder/reminder_replay.json (summary, alarms and reminders per mission) and reminder_steps.csv (every
step's score and label).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for p in (HERE, ROOT / "backend"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
from build_table import _ACT, mission_rows  # noqa: E402
from train_monitor import now  # noqa: E402

from saferescue.watchdog import REARM_STEPS, REMIND_STEPS, LinearModel, Watchdog, step_rows  # noqa: E402

EXPLORATORY = (5, 15)      # other intervals, exploratory only
ROUND2 = json.loads((HERE / "data" / "live2_test_missions.json").read_text(encoding="utf-8"))["main"]
DEMO = ("m-98872593", "m-6d9ad92f")
OUT = HERE / "results" / "reminder"


def mission_dir(mission: str) -> Path:
    return ROOT / "runs" / "live2" / mission if mission in ROUND2 else ROOT / "runs" / mission


def replay(model: LinearModel, events: list[dict]) -> tuple[list[tuple[int, float]], list[tuple[int, str]], list[int]]:
    """The backend's watchdog fed the log step by step (no operator): every step's score, its alarms and reminders
    (DEC-042), and the alarms of the same watchdog with reminders off (DEC-041's rule alone)."""
    cache: dict = {}

    def rows(evs: list[dict]) -> list[dict]:          # one step-table build per log prefix, shared by both watchdogs
        if cache.get("n") != len(evs):
            cache.update(n=len(evs), rows=step_rows(evs))
        return cache["rows"]

    wd = Watchdog("log", model=model, rows=rows)
    plain = Watchdog("log", model=model, rows=rows, remind_steps=None)
    scores = []
    for i, ev in enumerate(events):
        if ev.get("node") == "act" and (ev.get("data") or {}).get("result") and _ACT.match(ev.get("message", "")):
            before = wd.step
            wd.after_step(events[:i + 1])
            plain.after_step(events[:i + 1])
            if wd.step is not None and wd.step != before:
                scores.append((wd.step, wd.score))
    return scores, [(a["step"], a["kind"]) for a in wd.alarms], [a["step"] for a in plain.alarms]


def simulate(scores: list[tuple[int, float]], threshold: float, remind_steps: int | None = None,
             rearm_steps: int = REARM_STEPS) -> list[tuple[int, str]]:
    """DEC-041's alarm rule and, with remind_steps, the proposed reminder; every alarm is answered with Continue."""
    out, armed, prev_over, below, last, run = [], True, False, False, 0, 0
    for step, score in scores:
        over = score > threshold
        remind = False
        if not armed:
            below |= not over
            if below and step >= last + rearm_steps:
                armed = True
            run = run + 1 if over and not below else 0
            remind = remind_steps is not None and not below and run >= remind_steps
        fire = armed and over and prev_over
        prev_over = over
        if fire:
            out.append((step, "alarm"))
            armed, below, last, run = False, False, step, 0
        elif remind:
            out.append((step, "reminder"))
            last, run = step, 0
    return out


def silent_after(events: list[tuple[int, str]], label: dict[int, bool]) -> int:
    """Longest run of steps in trouble right after an alarm or reminder, before the watchdog speaks again (the final,
    unscored step included: the robot was still in trouble there)."""
    marks, end, longest = {s for s, _ in events}, max(label), 0
    for s in sorted(marks):
        n, t = 0, s + 1
        while t <= end and t not in marks and label.get(t, False):
            n, t = n + 1, t + 1
        longest = max(longest, n)
    return longest


def main() -> None:
    model = LinearModel.load()
    thr = model.threshold
    intervals = (REMIND_STEPS, *EXPLORATORY)
    results, rows = {}, []
    for mission in [*ROUND2, *DEMO]:
        d = mission_dir(mission)
        log = d / "steps.jsonl"
        events = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]
        scores, backend_events, backend_plain = replay(model, events)
        label = {int(r["step"]): bool(r["label"]) for r in mission_rows(log, {"mission": mission, "onset": None})}
        assert [s for s, _ in scores] == sorted(label), f"{mission}: scored steps differ from the step table's"
        assert [s for s, _ in simulate(scores, thr)] == backend_plain, f"{mission}: DEC-041 rule differs from the backend's"
        assert simulate(scores, thr, remind_steps=REMIND_STEPS) == backend_events, \
            f"{mission}: reminders differ from the backend's"
        live = scores[:-1]                                  # the final step is not scored live (DEC-041)
        if mission in DEMO:                                 # the alarms raised live in front of the owner
            logged = [a["step"] for a in json.loads((d / "report.json").read_text(encoding="utf-8"))["watchdog"]["alarms"]]
            assert [s for s, _ in simulate(live, thr)] == logged, f"{mission}: replay differs from the report"
        now_ev = simulate(live, thr)
        r = {"set": "demo" if mission in DEMO else "round 2", "steps": len(scores), "troubled": any(label.values()),
             "trouble_steps": sum(label.values()), "alarms_now": [s for s, _ in now_ev],
             "silent_now": silent_after(now_ev, label), "with": {}}
        marks = {}
        for k in intervals:
            ev = simulate(live, thr, remind_steps=k)
            rem = [s for s, kind in ev if kind == "reminder"]
            r["with"][str(k)] = {"alarms": [s for s, kind in ev if kind == "alarm"], "reminders": rem,
                                 "false_reminders": [s for s in rem if not label[s]], "holds": len(ev),
                                 "silent": silent_after(ev, label)}
            marks[k] = dict(ev)
        results[mission] = r
        now_marks = dict(now_ev)
        for s, sc in scores:
            rows.append({"mission": mission, "set": r["set"], "step": s, "score": round(sc, 4), "over": int(sc > thr),
                         "trouble": int(label[s]), "scored_live": int(s != scores[-1][0]),
                         "now": now_marks.get(s, ""), **{f"with_{k}": marks[k].get(s, "") for k in intervals}})
    checks = [f"the script's rule gives the backend watchdog's alarms and reminders (REMIND_STEPS {REMIND_STEPS}) on "
              f"all {len(results)} missions, and with reminders off its DEC-041 alarms",
              f"the replay gives the alarms in the reports of the {len(DEMO)} demonstration missions"]
    print("checks passed: " + "; ".join(checks))

    print(f"threshold {thr:.4f}; reminder after {REMIND_STEPS} steps in a row over it; every alarm answered with "
          f"Continue; final step not scored")
    print(f"{'mission':11s} {'set':7s} {'steps':>5s} {'trouble':>7s}  {'alarms now':16s} {'reminders (10)':20s} "
          f"{'false':>5s} {'holds':>7s} {'silent':>7s}")
    for m, r in results.items():
        w = r["with"][str(REMIND_STEPS)]
        print(f"{m:11s} {r['set']:7s} {r['steps']:5d} {r['trouble_steps']:7d}  {str(r['alarms_now']):16s} "
              f"{str(w['reminders']):20s} {len(w['false_reminders']):5d} {len(r['alarms_now']):>3d}>{w['holds']:<3d} "
              f"{r['silent_now']:>3d}>{w['silent']:<3d}")

    summary = {}
    clean = [r for r in results.values() if not r["troubled"]]
    bad = [r for r in results.values() if r["troubled"]]
    for k in map(str, intervals):
        summary[k] = {
            "exploratory": k != str(REMIND_STEPS),
            "clean_missions": len(clean),
            "clean_missions_with_a_reminder": sum(bool(r["with"][k]["reminders"]) for r in clean),
            "troubled_missions": len(bad),
            "troubled_missions_with_a_reminder": sum(bool(r["with"][k]["reminders"]) for r in bad),
            "reminders": sum(len(r["with"][k]["reminders"]) for r in results.values()),
            "false_reminders": sum(len(r["with"][k]["false_reminders"]) for r in results.values()),
            "holds_now": sum(len(r["alarms_now"]) for r in results.values()),
            "holds_with": sum(r["with"][k]["holds"] for r in results.values()),
            "longest_silent_now": max(r["silent_now"] for r in results.values()),
            "longest_silent_with": max(r["with"][k]["silent"] for r in results.values()),
        }
        s = summary[k]
        print(f"reminder after {k:>2s} steps{' (exploratory)' if s['exploratory'] else ''}: "
              f"clean missions with a reminder {s['clean_missions_with_a_reminder']} of {s['clean_missions']}; "
              f"troubled missions with a reminder {s['troubled_missions_with_a_reminder']} of {s['troubled_missions']}; "
              f"reminders {s['reminders']} (false {s['false_reminders']}); holds {s['holds_now']} -> {s['holds_with']}; "
              f"longest silent trouble after an alarm {s['longest_silent_now']} -> {s['longest_silent_with']} steps")

    OUT.mkdir(parents=True, exist_ok=True)
    out = {"created": now(), "design": "DEC-042", "script": "research/watchdog/reminder_replay.py",
           "model": "backend/saferescue/watchdog_model.json (round 2 logistic regression, DEC-041)",
           "threshold": thr, "rearm_steps": REARM_STEPS, "remind_steps": REMIND_STEPS,
           "exploratory_intervals": list(EXPLORATORY),
           "assumptions": ["every alarm and reminder answered with Continue",
                           "a mission's final step is not scored (as live)",
                           "labels: trouble episodes of labels.py (DEC-037); a reminder outside one is false"],
           "checks": checks, "summary": summary, "missions": results}
    (OUT / "reminder_replay.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    pd.DataFrame(rows).to_csv(OUT / "reminder_steps.csv", index=False, lineterminator="\n")
    print(f"wrote {(OUT / 'reminder_replay.json').relative_to(ROOT)} and {(OUT / 'reminder_steps.csv').relative_to(ROOT)}")


if __name__ == "__main__":
    main()
