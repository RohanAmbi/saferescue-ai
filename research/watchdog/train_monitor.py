"""Phase 7 part 2 (DEC-037): train the monitors on the simulated step table, compare them, and test them once on the
live missions.

  python -P -E research/watchdog/train_monitor.py sim    # split, 5-fold CV, thresholds, simulated test; freezes models
  python -P -E research/watchdog/train_monitor.py real   # once, after `sim`: the frozen monitors on the live missions
                                                         #   (--main-only: without the exploratory variant below)
Round 2 (DEC-039):
  python -P -E research/watchdog/train_monitor.py sim --table research/watchdog/data/steps_sim2.csv.gz \
      --out-dir research/watchdog/results/round2
  python -P -E research/watchdog/train_monitor.py real --out-dir research/watchdog/results/round2 \
      --live-table research/watchdog/data/steps_live2.csv.gz \
      --live-missions research/watchdog/data/live2_test_missions.json \
      --control-dir research/watchdog/results --control-prefix round1_

Exploratory, alongside the design: training on easy + hard and testing on debris; and a variant of the three learned
monitors without SIGNATURES, inputs that tell the simulated drivers apart rather than trouble.

Monitors: R0, the agent's own rules as alarms (a no-progress or dithering rejection; the fourth obstructed move in a
row, where the agent ends the mission); R1, two tuned thresholds (rejections in the last 5 steps; steps since the last
new best); logistic regression; XGBoost, with SHAP reasons for each alarm; Isolation Forest, trained on good-mission
steps only (no labels). A monitor alarms when its score is above its threshold on two consecutive steps of a mission;
R0 alarms on the step its rule fires, as the agent itself reacts on that step.

A mission's outcome is set by its first alarm: detected (the alarm falls on a positive step: fault active, or inside a
trouble episode; see labels.py), false alarm (on a negative step), missed (no alarm, but positive steps), quiet (no
alarm, no positive steps). Delay: steps from the start of the positive stretch holding the alarm (a fault's onset) to
the alarm. Settings and thresholds come from out-of-fold scores of a 5-fold cross-validation, grouped by mission, on the
training missions: the highest detection rate among thresholds that leave at most 5% of good missions with a false
alarm (ties: shorter median delay).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import pickle
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.model_selection import StratifiedKFold, train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from build_table import FEATURES  # noqa: E402

DATA, RESULTS = HERE / "data", HERE / "results"
IST = timezone(timedelta(hours=5, minutes=30))
SEED = 0
TEST_SHARE = 0.2
FOLDS = 5
MAX_GOOD_FALSE_ALARMS = 0.05
N_THRESHOLDS = 800
# Inputs that tell the simulated drivers apart rather than trouble: faulty missions always run to the step limit, and
# the scripted bumper always drives exactly 1.5 m. A variant of the learned monitors leaves them out (exploratory).
SIGNATURES = ("step", "moved_m")
OUTCOMES = ("detected", "false_alarm", "missed", "quiet")


def now() -> str:
    return datetime.now(IST).strftime("%d-%m-%Y %H:%M:%S IST")


def _rate(flags) -> float | None:
    return round(float(np.mean(flags)), 4) if len(flags) else None


def _median(values) -> float | None:
    values = np.asarray(values, float)
    return float(np.median(values)) if len(values) else None


class Missions:
    """A step table sorted by mission and step, with each mission's row range and labels."""

    def __init__(self, df: pd.DataFrame):
        self.df = df.sort_values(["mission", "step"], kind="stable").reset_index(drop=True)
        mission = self.df["mission"].to_numpy()
        n = len(mission)
        self.first_row = np.r_[True, mission[1:] != mission[:-1]] if n else np.zeros(0, bool)
        self.starts = np.flatnonzero(self.first_row)
        self.ends = np.r_[self.starts[1:], n]
        self.ids = mission[self.starts]
        self.y = self.df["label"].to_numpy().astype(bool)
        self.step = self.df["step"].to_numpy()
        self.driver = self.df["driver"].astype(str).to_numpy()[self.starts]
        self.layout = self.df["layout"].fillna("").astype(str).to_numpy()[self.starts]
        self.good = self.driver == "good"
        self.fault = ~self.good & (self.driver != "live")
        self.troubled = np.logical_or.reduceat(self.y, self.starts) if n else np.zeros(0, bool)
        stretch = np.arange(n)          # row index where each positive row's positive stretch starts
        for i in range(1, n):
            if self.y[i] and self.y[i - 1] and not self.first_row[i]:
                stretch[i] = stretch[i - 1]
        self.stretch_start = stretch

    def first_alarms(self, over, two_step: bool = True) -> np.ndarray:
        """Row index of each mission's first alarm, or -1. `over`: per row, the score is above the threshold."""
        alarm = np.asarray(over, bool)
        if two_step:
            prev = np.r_[False, alarm[:-1]]
            prev[self.first_row] = False
            alarm = alarm & prev
        hits = np.flatnonzero(alarm)
        if not len(hits):
            return np.full(len(self.starts), -1)
        pos = np.searchsorted(hits, self.starts)
        cand = hits[np.minimum(pos, len(hits) - 1)]
        return np.where((pos < len(hits)) & (cand >= self.starts) & (cand < self.ends), cand, -1)

    def outcomes(self, first: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        at = np.maximum(first, 0)
        out = np.where(first < 0, np.where(self.troubled, "missed", "quiet"),
                       np.where(self.y[at], "detected", "false_alarm"))
        delay = np.where(out == "detected", self.step[at] - self.step[self.stretch_start[at]], np.nan)
        return out, delay

    def summary(self, first: np.ndarray) -> dict:
        out, delay = self.outcomes(first)
        det = out == "detected"
        res = {"missions": int(len(out)), "troubled": int(self.troubled.sum()),
               "detection_rate": _rate(det[self.troubled]),
               "false_alarm_good": _rate(out[self.good] == "false_alarm"),
               "false_alarm_fault_before_onset": _rate(out[self.fault] == "false_alarm"),
               "false_alarm_clean": _rate(out[~self.troubled] == "false_alarm"),
               "median_delay": _median(delay[det]), "by_driver": {}}
        for d in sorted(set(self.driver)):
            sel = self.driver == d
            res["by_driver"][d] = {"missions": int(sel.sum()), "troubled": int(self.troubled[sel].sum()),
                                   **{k: int((out[sel] == k).sum()) for k in OUTCOMES},
                                   "median_delay": _median(delay[sel & det])}
        return res

    def episodes(self) -> dict[str, list[list[int]]]:
        """Each mission's positive stretches as [first step, last step]."""
        spans = {}
        for m, a, b in zip(self.ids, self.starts, self.ends):
            runs, i = [], a
            while i < b:
                if self.y[i]:
                    j = i
                    while j + 1 < b and self.y[j + 1]:
                        j += 1
                    runs.append([int(self.step[i]), int(self.step[j])])
                    i = j + 1
                else:
                    i += 1
            spans[m] = runs
        return spans


# ----------------------------------------------------------------------------------------------------------- monitors

class Monitor:
    name = ""
    two_step = True
    learns = True                       # fitted on data (else a fixed rule)
    fixed_threshold: float | None = None
    grid: list[dict] = [{}]

    def __init__(self, features: list[str], **params):
        self.features, self.params = list(features), params

    def fit(self, df: pd.DataFrame) -> "Monitor":
        return self

    def score(self, df: pd.DataFrame) -> np.ndarray:
        raise NotImplementedError


class AgentRules(Monitor):
    """R0: the agent's own rules as alarms: a no-progress or dithering rejection, or the fourth obstructed move in a row."""
    name, two_step, learns, fixed_threshold = "R0_agent_rules", False, False, 0.5

    def score(self, df):
        return ((df["rej_no_progress"] + df["rej_dither"] > 0) | (df["obstructed_streak"] >= 4)).to_numpy(float)


class TwoThresholds(Monitor):
    """R1: at least `a` rejections in the last 5 steps, or at least `b` steps since the last new best."""
    name, learns = "R1_two_thresholds", False
    grid = [{"a": a, "b": b} for a in range(1, 16) for b in range(3, 41)]

    def score(self, df):
        return ((df["rej_all_5"] >= self.params["a"]) | (df["since_best"] >= self.params["b"])).to_numpy(float)


class Logistic(Monitor):
    name = "logistic_regression"
    grid = [{"C": c} for c in (0.01, 0.1, 1.0, 10.0)]

    def fit(self, df):
        self.model = make_pipeline(SimpleImputer(strategy="median", add_indicator=True), StandardScaler(),
                                   LogisticRegression(C=self.params["C"], class_weight="balanced", max_iter=5000))
        self.model.fit(df[self.features].to_numpy(float), df["label"].to_numpy())
        return self

    def score(self, df):
        return self.model.predict_proba(df[self.features].to_numpy(float))[:, 1]


class Boosted(Monitor):
    name = "xgboost"
    grid = [{"max_depth": d, "n_estimators": n} for d in (2, 4) for n in (150, 400)]

    def fit(self, df):
        self.model = XGBClassifier(**self.params, learning_rate=0.05, subsample=0.8, colsample_bytree=0.8,
                                   tree_method="hist", random_state=SEED, n_jobs=4, eval_metric="logloss")
        self.model.fit(df[self.features], df["label"])
        return self

    def score(self, df):
        return self.model.predict_proba(df[self.features])[:, 1]

    def shap_values(self, df: pd.DataFrame) -> np.ndarray:
        import shap
        return np.asarray(shap.TreeExplainer(self.model).shap_values(df[self.features]))

    def reasons(self, rows: pd.DataFrame, top: int = 3) -> list[list[dict]]:
        """For each row, the `top` features that raised its score most (SHAP values, log-odds)."""
        if rows.empty:
            return []
        values = self.shap_values(rows)
        out = []
        for vals, (_, row) in zip(values, rows.iterrows()):
            out.append([{"feature": self.features[j], "value": _num(row[self.features[j]]),
                         "shap": round(float(vals[j]), 3)} for j in np.argsort(vals)[::-1][:top] if vals[j] > 0])
        return out

    def importance(self, df: pd.DataFrame, top: int = 10) -> list[dict]:
        mean_abs = np.abs(self.shap_values(df)).mean(axis=0)
        return [{"feature": self.features[j], "mean_abs_shap": round(float(mean_abs[j]), 4)}
                for j in np.argsort(mean_abs)[::-1][:top]]


class Isolation(Monitor):
    name = "isolation_forest"

    def fit(self, df):
        good = df[df["driver"] == "good"]          # good-mission steps only: no labels used
        self.model = make_pipeline(SimpleImputer(strategy="median", add_indicator=True),
                                   IsolationForest(n_estimators=300, random_state=SEED))
        self.model.fit(good[self.features].to_numpy(float))
        return self

    def score(self, df):
        return -self.model.score_samples(df[self.features].to_numpy(float))


MONITORS = (AgentRules, TwoThresholds, Logistic, Boosted, Isolation)


def _num(v):
    v = float(v)
    return None if math.isnan(v) else round(v, 3)


# ------------------------------------------------------------------------------------------------- training protocol

def strata(tab: Missions) -> np.ndarray:
    return np.array([f"{d}/{lay}" for d, lay in zip(tab.driver, tab.layout)])


def mission_folds(tab: Missions) -> np.ndarray:
    """Fold number per row: the missions in FOLDS folds, stratified by driver and layout."""
    fold = np.empty(len(tab.ids), int)
    for k, (_, idx) in enumerate(StratifiedKFold(FOLDS, shuffle=True, random_state=SEED).split(tab.ids, strata(tab))):
        fold[idx] = k
    return np.repeat(fold, tab.ends - tab.starts)


def choose_threshold(tab: Missions, scores: np.ndarray, two_step: bool) -> tuple[float, dict]:
    """The threshold with the highest detection rate among those leaving <= 5% of good missions with a false alarm."""
    s = np.asarray(scores, float)
    pair = np.minimum(s, np.r_[-np.inf, s[:-1]]) if two_step else s.copy()   # what a two-step alarm must exceed
    if two_step:
        pair[tab.first_row] = -np.inf
    finite = pair[np.isfinite(pair)]
    cands = np.unique(np.quantile(finite, np.linspace(0, 1, N_THRESHOLDS + 1))) if len(finite) else np.array([np.inf])
    best = None
    for th in cands:
        out, delay = tab.outcomes(tab.first_alarms(s > th, two_step))
        if tab.good.any() and np.mean(out[tab.good] == "false_alarm") > MAX_GOOD_FALSE_ALARMS:
            continue
        det = out == "detected"
        key = (float(np.mean(det[tab.troubled])) if tab.troubled.any() else 0.0,
               -float(np.median(delay[det])) if det.any() else -np.inf, float(th))
        if best is None or key > best[0]:
            best = (key, float(th))
    th = best[1]
    return th, tab.summary(tab.first_alarms(s > th, two_step))


def out_of_fold(cls, params: dict, features: list[str], tab: Missions, folds: np.ndarray) -> np.ndarray:
    s = np.empty(len(tab.df))
    for k in range(FOLDS):
        held = folds == k
        s[held] = cls(features, **params).fit(tab.df[~held]).score(tab.df[held])
    return s


def train(cls, features: list[str], tab: Missions) -> tuple[Monitor, float, dict]:
    """Settings and threshold by grouped cross-validation on `tab`; then the monitor refitted on all of `tab`."""
    folds = mission_folds(tab)
    tried = []
    for params in cls.grid:
        s = out_of_fold(cls, params, features, tab, folds) if cls.learns else cls(features, **params).score(tab.df)
        if cls.fixed_threshold is not None:
            th = cls.fixed_threshold
            cv = tab.summary(tab.first_alarms(s > th, cls.two_step))
        else:
            th, cv = choose_threshold(tab, s, cls.two_step)
        tried.append((params, th, cv))
    params, th, cv = max(tried, key=lambda t: (t[2]["detection_rate"] or 0.0,
                                               -(t[2]["median_delay"] if t[2]["median_delay"] is not None else 1e9)))
    model = cls(features, **params).fit(tab.df)
    return model, th, {"settings": params, "threshold": round(th, 6), "settings_tried": len(tried), "cv": cv}


def evaluate(model: Monitor, th: float, tab: Missions) -> tuple[dict, np.ndarray, np.ndarray]:
    s = model.score(tab.df)
    first = tab.first_alarms(s > th, model.two_step)
    res = tab.summary(first)
    if 0 < tab.y.sum() < len(tab.y):
        res["step_roc_auc"] = round(float(roc_auc_score(tab.y, s)), 4)
        res["step_pr_auc"] = round(float(average_precision_score(tab.y, s)), 4)
    return res, first, s


def alarm_reasons(model: Boosted, tab: Missions, first: np.ndarray) -> dict:
    hit = first >= 0
    rows = tab.df.iloc[first[hit]]
    return {m: {"step": int(tab.step[i]), "reasons": r}
            for m, i, r in zip(tab.ids[hit], first[hit], model.reasons(rows))}


def subset(df: pd.DataFrame, missions) -> Missions:
    return Missions(df[df["mission"].isin(set(missions))])


def run_sim(args) -> None:
    df = pd.read_csv(args.table)
    features = [f for f in FEATURES if f not in args.drop]
    every = Missions(df)
    train_ids, test_ids = train_test_split(every.ids, test_size=TEST_SHARE, stratify=strata(every),
                                           random_state=SEED)
    tr, te = subset(df, train_ids), subset(df, test_ids)
    results = {"created": now(), "design": "DEC-037", "table": Path(args.table).name, "features": features,
               "dropped_features": list(args.drop),
               "data": {"missions": len(every.ids), "steps": len(df), "positive_steps": int(every.y.sum()),
                        "train_missions": len(tr.ids), "test_missions": len(te.ids),
                        "missions_by_driver": {d: int((every.driver == d).sum()) for d in sorted(set(every.driver))},
                        "troubled_good_missions": int((every.troubled & every.good).sum())},
               "protocol": {"seed": SEED, "test_share": TEST_SHARE, "folds": FOLDS,
                            "max_good_false_alarms": MAX_GOOD_FALSE_ALARMS, "alarm": "two consecutive steps (R0: one)"},
               "monitors": {}, "exploratory": {}}
    frozen = {}
    for cls in MONITORS:
        model, th, info = train(cls, features, tr)
        info["test"], first, _ = evaluate(model, th, te)
        if isinstance(model, Boosted):
            info["test_alarm_reasons"] = alarm_reasons(model, te, first)
            info["shap_importance_test"] = model.importance(te.df)
        results["monitors"][cls.name] = info
        frozen[cls.name] = {"model": model, "threshold": th}
        print(f"{cls.name:22s} {line(info['cv'])}   test: {line(info['test'])}", flush=True)
    if {"easy", "hard", "debris"} <= set(every.layout):
        eh, deb = Missions(df[df["layout"].isin(["easy", "hard"])]), Missions(df[df["layout"] == "debris"])
        transfer = {}
        for cls in MONITORS:
            model, th, info = train(cls, features, eh)
            info["test"], _, _ = evaluate(model, th, deb)
            transfer[cls.name] = {k: info[k] for k in ("settings", "threshold", "test")}
            print(f"  easy+hard -> debris  {cls.name:22s} {line(info['test'])}", flush=True)
        results["exploratory"]["train_easy_hard_test_debris"] = transfer
    variant_features = [f for f in features if f not in SIGNATURES]
    variants = {}
    if variant_features != features:
        report = {}
        for cls in (Logistic, Boosted, Isolation):
            model, th, info = train(cls, variant_features, tr)
            info["test"], _, _ = evaluate(model, th, te)
            if isinstance(model, Boosted):
                info["shap_importance_test"] = model.importance(te.df)
            report[cls.name] = info
            variants[cls.name] = {"model": model, "threshold": th}
            print(f"  without signatures   {cls.name:22s} {line(info['cv'])}   test: {line(info['test'])}", flush=True)
        results["exploratory"]["without_signatures"] = {"dropped": list(SIGNATURES), "monitors": report}
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    blob = pickle.dumps({"created": results["created"], "features": features, "monitors": frozen,
                         "variant_features": variant_features, "variants": variants})
    (out_dir / "frozen_monitors.pkl").write_bytes(blob)
    results["frozen_monitors_sha256"] = hashlib.sha256(blob).hexdigest()
    (out_dir / "monitor_results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"results -> {out_dir / 'monitor_results.json'}; frozen monitors sha256 {results['frozen_monitors_sha256'][:16]}")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_frozen(out_dir: Path) -> tuple[dict, str]:
    """The monitors frozen by a `sim` run, checked against the hash that run recorded."""
    results = json.loads((out_dir / "monitor_results.json").read_text(encoding="utf-8"))
    blob = (out_dir / "frozen_monitors.pkl").read_bytes()
    digest = hashlib.sha256(blob).hexdigest()
    if digest != results["frozen_monitors_sha256"]:
        sys.exit(f"{out_dir / 'frozen_monitors.pkl'} does not match the hash recorded by its `sim` run")
    return pickle.loads(blob), digest


def monitor_sets(frozen: dict, prefix: str, main_only: bool) -> dict:
    sets = {f"{prefix}{name}": f for name, f in frozen["monitors"].items()}
    if not main_only:
        sets.update({f"{prefix}{name}_without_signatures": f for name, f in frozen.get("variants", {}).items()})
    return sets


def run_real(args) -> None:
    out_dir = Path(args.out_dir)
    results = json.loads((out_dir / "monitor_results.json").read_text(encoding="utf-8"))
    if "real_test" in results and not args.force:
        sys.exit("The real test has already run (it runs once: DEC-037, DEC-039). Use --force only to reproduce it.")
    frozen, digest = load_frozen(out_dir)
    sets = monitor_sets(frozen, "", args.main_only)
    real = {"created": now(), "frozen_monitors_sha256": digest}
    if args.control_dir:                    # e.g. round 1's monitors as the control for round 2 (DEC-039)
        control, control_digest = load_frozen(Path(args.control_dir))
        sets.update(monitor_sets(control, args.control_prefix, args.main_only))
        real.update({"control_dir": Path(args.control_dir).name, "control_prefix": args.control_prefix,
                     "control_frozen_monitors_sha256": control_digest})
    table_path, list_path = Path(args.live_table), Path(args.live_missions)
    live = pd.read_csv(table_path)
    lists = json.loads(list_path.read_text(encoding="utf-8"))
    real.update({"live_table": table_path.name, "live_table_sha256": sha256(table_path),
                 "mission_list": list_path.name, "mission_list_sha256": sha256(list_path),
                 "mission_list_created": lists["created"]})
    for part in [p for p in ("main", "older") if lists.get(p)]:
        tab = subset(live, lists[part])
        spans = tab.episodes()
        info = tab.df.groupby("mission").agg(prompt_version=("prompt_version", "first"), outcome=("outcome", "first"),
                                             steps=("step", "max"))
        per = {m: {"prompt_version": info.loc[m, "prompt_version"], "outcome": info.loc[m, "outcome"],
                   "steps": int(info.loc[m, "steps"]), "episodes": spans[m]} for m in tab.ids}
        summary = {}
        for name, f in sets.items():
            model, th = f["model"], f["threshold"]
            summary[name], first, _ = evaluate(model, th, tab)
            out, delay = tab.outcomes(first)
            why = alarm_reasons(model, tab, first) if isinstance(model, Boosted) else {}
            for i, m in enumerate(tab.ids):
                per[m][name] = {"first_alarm_step": int(tab.step[first[i]]) if first[i] >= 0 else None,
                                "outcome": str(out[i]), "delay": None if np.isnan(delay[i]) else int(delay[i]),
                                **({"reasons": why[m]["reasons"]} if m in why else {})}
            print(f"{part:5s} {name:22s} {line(summary[name])}")
        real[part] = {"summary": summary, "missions": per}
    results["real_test"] = real
    (out_dir / "monitor_results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"real test -> {out_dir / 'monitor_results.json'}")


def line(s: dict) -> str:
    def f(v, pct=True):
        return "  -  " if v is None else (f"{100 * v:5.1f}%" if pct else f"{v:5.1f}")
    return (f"det {f(s['detection_rate'])}  FA good {f(s['false_alarm_good'])}  "
            f"FA fault {f(s['false_alarm_fault_before_onset'])}  FA clean {f(s['false_alarm_clean'])}  "
            f"delay {f(s['median_delay'], False)}" +
            (f"  AUC {s['step_roc_auc']:.3f} PR {s['step_pr_auc']:.3f}" if "step_roc_auc" in s else ""))


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=("sim", "real"))
    ap.add_argument("--table", default=str(DATA / "steps_sim.csv.gz"), help="simulated step table (mode sim)")
    ap.add_argument("--out-dir", default=str(RESULTS), help="where results and frozen monitors go")
    ap.add_argument("--drop", nargs="*", default=[], help="features to leave out (mode sim)")
    ap.add_argument("--force", action="store_true", help="repeat the real test (reproduction only)")
    ap.add_argument("--main-only", action="store_true", help="real test: leave out the variant without signatures")
    ap.add_argument("--live-table", default=str(DATA / "steps_live.csv.gz"), help="real test: the live step table")
    ap.add_argument("--live-missions", default=str(DATA / "real_test_missions.json"),
                    help="real test: the fixed list of test missions ('main', optionally 'older')")
    ap.add_argument("--control-dir", help="real test: also score the monitors frozen in this directory (a control)")
    ap.add_argument("--control-prefix", default="control_", help="name prefix for the control monitors")
    args = ap.parse_args(argv)
    run_sim(args) if args.mode == "sim" else run_real(args)


if __name__ == "__main__":
    import train_monitor   # run from the module, so the frozen monitors pickle as train_monitor.X, not __main__.X
    train_monitor.main()
