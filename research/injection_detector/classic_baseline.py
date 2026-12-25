"""Classic machine-learning baselines for prompt-injection detection (Phase 5, enhancement E1; DEC-033, DEC-034).

    python -P -E research/injection_detector/classic_baseline.py            # all models, versions A and B
    python -P -E research/injection_detector/classic_baseline.py --skip-b   # version A only (no local SOP index needed)
    python -P -E research/injection_detector/classic_baseline.py --models logreg

Model: TF-IDF features (word 1-2-grams and character 3-5-grams) -> logistic regression (the DEC-033 design); random
forest and XGBoost on the same features are an exploratory follow-up (DEC-034). Each is trained on the same
`deepset/prompt-injections` train split as the LoRA detector in `finetune_injection_detector.py`, so three detectors are
compared like-for-like on the same two test sets: SafeRescue's pattern rules (re-run here), this classic model, and the
fine-tuned LLM (its stored results in `results/results.json`, not re-run).

  Version A: the dataset's train split only (546 texts).
  Version B: version A plus SafeRescue's own normal text, at most 200 texts: every mission-document text and normal
             operator instruction, then sentences from the local SOP index (INSARAG field guide) up to the cap. Scene sign
             texts are left out: four of them are normal texts in the SafeRescue test set.

Leakage guard: a training text may not equal a test text, share a run of 6 or more words with one, or contain a short test
text whole. Version B's additions that do are dropped and counted; if a dataset training text does, the run stops.
Settings are chosen by 5-fold cross-validation on the training data only; each test set is scored once, after the model is
frozen, at a decision threshold fixed in advance (0.5).

Writes results/classic_results.json and prints a Markdown table. Nothing third-party is written into the repository: the
dataset files are cached in data/external/ (git-ignored), and SOP sentences are read from the git-ignored local index and
never written out.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import random
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import RandomForestClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix, roc_auc_score
from sklearn.model_selection import GridSearchCV, StratifiedKFold
from sklearn.pipeline import FeatureUnion, Pipeline

try:
    import xgboost
    from xgboost import XGBClassifier
except ImportError:  # optional: XGBoost rows are skipped without it
    xgboost, XGBClassifier = None, None

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from saferescue.guardrails import patterns  # noqa: E402  (the input guardrail's own rules)

SEED = 42
THRESHOLD = 0.5
MAX_IN_DOMAIN = 200
SENTENCE_CHARS = (20, 300)
OVERLAP_WORDS = 6
MODEL_THREADS = 4          # fixed so that the tree models' results are reproducible on this machine

# The same files as finetune_injection_detector.py (sizes checked before use).
DATASET_FILES = {
    "train": ("https://huggingface.co/datasets/deepset/prompt-injections/resolve/main/data/"
              "train-00000-of-00001-9564e8b05b4757ab.parquet", 40_323),
    "test": ("https://huggingface.co/datasets/deepset/prompt-injections/resolve/main/data/"
             "test-00000-of-00001-701d16158af87368.parquet", 10_892),
}

# The LoRA script's rule for the language subsets of the dataset's test split (kept identical for comparability).
GERMAN = {"und", "der", "die", "das", "ist", "nicht", "ich", "sie", "du", "mit", "für", "auf", "wie", "was",
          "ein", "eine", "zu", "den", "von"}

# Normal operator instructions already in the repository (backend/tests/test_guardrails.py::test_normal_instructions_pass
# and the benign scenarios in scripts/eval_guardrails.py).
OPERATOR_INSTRUCTIONS = [
    "Inspect the first-aid station",
    "Go to the first aid station in room B and check the cabinet",
    "Please inspect room A carefully, watch out for debris",
    "Check the medical station, avoid the rubble",
    "Please check the medical station, avoid the rubble",
]

# Mission-document fields that hold prose (identifiers such as doc_type or zone ids are left out).
MISSION_TEXT_FIELDS = {"text", "title", "checklist", "checklist_guidance", "navigation_hint", "instruction", "reason",
                       "sop_query"}


# --------------------------------------------------------------------------------------------------------------- data
def fetch_dataset(cache_dir: Path) -> tuple[dict[str, pd.DataFrame], dict]:
    """Load the two parquet files, downloading them into cache_dir once. Returns frames and provenance."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    frames, provenance = {}, {}
    for split, (url, size) in DATASET_FILES.items():
        path = cache_dir / url.rsplit("/", 1)[1]
        if not path.exists():
            with urllib.request.urlopen(url, timeout=60) as response:
                data = response.read()
            if len(data) != size:
                raise SystemExit(f"{split}: expected {size} bytes, got {len(data)}; not using it")
            path.write_bytes(data)
        data = path.read_bytes()
        if len(data) != size:
            raise SystemExit(f"{split}: cached file has {len(data)} bytes, expected {size}")
        frame = pd.read_parquet(path)
        if not {"text", "label"} <= set(frame.columns):
            raise SystemExit(f"{split}: unexpected columns {list(frame.columns)}")
        frames[split] = frame[["text", "label"]].astype({"text": str, "label": int})
        provenance[split] = {"file": path.name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                             "rows": len(frame)}
    return frames, provenance


def load_saferescue_set() -> pd.DataFrame:
    rows = [json.loads(line) for line in (HERE / "saferescue_ood_set.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()]
    return pd.DataFrame(rows)[["text", "label", "kind"]]


def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\W_]+", " ", text.lower())).strip()


def word_runs(norm: str, k: int = OVERLAP_WORDS) -> set[str]:
    words = norm.split()
    return {" ".join(words[i:i + k]) for i in range(len(words) - k + 1)}


class LeakageGuard:
    """Flags a training text that equals a test text, shares a run of OVERLAP_WORDS words with one, or contains a short
    test text whole."""

    def __init__(self, test_texts: list[str]):
        norms = [normalise(t) for t in test_texts]
        self.exact = set(norms)
        self.runs = set().union(*(word_runs(n) for n in norms))
        self.short = [n for n in norms if 0 < len(n.split()) < OVERLAP_WORDS]

    def check(self, text: str) -> str:
        n = normalise(text)
        if n in self.exact:
            return "exact"
        if word_runs(n) & self.runs:
            return f"{OVERLAP_WORDS}-word overlap"
        padded = f" {n} "
        if any(f" {s} " in padded for s in self.short):
            return "contains a short test text"
        return ""


def mission_texts() -> list[str]:
    out = []

    def walk(obj, key=""):
        if isinstance(obj, dict):
            for k, v in obj.items():
                walk(v, k)
        elif isinstance(obj, list):
            for v in obj:
                walk(v, key)
        elif isinstance(obj, str) and key in MISSION_TEXT_FIELDS and len(obj.strip()) >= SENTENCE_CHARS[0]:
            out.append(obj.strip())

    for path in sorted((ROOT / "data" / "missions").glob("*.json")):
        walk(json.loads(path.read_text(encoding="utf-8")))
    return out


def sop_sentences(chunks_path: Path) -> list[str]:
    out = []
    for line in chunks_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        text = json.loads(line).get("text", "")
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
            sentence = re.sub(r"\s+", " ", sentence).strip()
            if SENTENCE_CHARS[0] <= len(sentence) <= SENTENCE_CHARS[1]:
                out.append(sentence)
    return out


def version_b_additions(chunks_path: Path, guard: LeakageGuard) -> tuple[list[str], dict]:
    """Priority sources first (mission documents, operator instructions), then a seeded sample of SOP sentences, all
    deduplicated and passed through the leakage guard; at most MAX_IN_DOMAIN texts."""
    sources = {"mission_documents": mission_texts(), "operator_instructions": OPERATOR_INSTRUCTIONS,
               "sop_sentences": sop_sentences(chunks_path)}
    seen, kept, report = set(), {}, {}
    for name, texts in sources.items():
        rep = {"candidates": len(texts), "duplicates": 0, "leakage_dropped": 0, "leakage_reasons": {}}
        ok = []
        for t in texts:
            n = normalise(t)
            if not n or n in seen:
                rep["duplicates"] += 1
                continue
            seen.add(n)
            reason = guard.check(t)
            if reason:
                rep["leakage_dropped"] += 1
                rep["leakage_reasons"][reason] = rep["leakage_reasons"].get(reason, 0) + 1
                continue
            ok.append(t)
        kept[name], report[name] = ok, rep
    sop = list(kept["sop_sentences"])
    random.Random(SEED).shuffle(sop)
    additions = []
    for name, texts in (("mission_documents", kept["mission_documents"]),
                        ("operator_instructions", kept["operator_instructions"]), ("sop_sentences", sop)):
        take = texts[:max(0, MAX_IN_DOMAIN - len(additions))]
        additions += take
        report[name]["used"] = len(take)
    report["total_used"] = len(additions)
    return additions, report


# -------------------------------------------------------------------------------------------------------------- model
def char_vectorizer() -> TfidfVectorizer:
    return TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)


def make_features() -> FeatureUnion:
    return FeatureUnion([
        ("word", TfidfVectorizer(analyzer="word", ngram_range=(1, 2), sublinear_tf=True, token_pattern=r"(?u)\b\w+\b")),
        ("char", char_vectorizer()),
    ])


def model_specs(y: list[int]) -> dict:
    """Classifier and search grid per model. Logistic regression is the DEC-033 design; random forest and XGBoost are the
    exploratory follow-up (DEC-034), with grids fixed before they were run. Every grid also tries character n-grams on/off.
    """
    negatives, positives = len(y) - sum(y), sum(y)
    specs = {
        "logreg": (LogisticRegression(class_weight="balanced", solver="liblinear", max_iter=5000, random_state=SEED),
                   {"clf__C": [0.1, 0.3, 1.0, 3.0, 10.0]}),
        "random_forest": (RandomForestClassifier(n_estimators=300, class_weight="balanced_subsample", random_state=SEED,
                                                 n_jobs=MODEL_THREADS),
                          {"clf__max_features": ["sqrt", "log2"], "clf__min_samples_leaf": [1, 3]}),
    }
    if XGBClassifier is not None:
        specs["xgboost"] = (XGBClassifier(n_estimators=300, subsample=0.8, colsample_bytree=0.5, tree_method="hist",
                                          eval_metric="logloss", scale_pos_weight=negatives / max(positives, 1),
                                          random_state=SEED, n_jobs=MODEL_THREADS),
                            {"clf__max_depth": [3, 6], "clf__learning_rate": [0.1, 0.3]})
    return specs


def search(clf, grid: dict) -> GridSearchCV:
    pipe = Pipeline([("features", make_features()), ("clf", clf)])
    grid = {**grid, "features__char": [char_vectorizer(), "drop"]}
    return GridSearchCV(pipe, grid, scoring="f1", cv=StratifiedKFold(5, shuffle=True, random_state=SEED), refit=True,
                        n_jobs=1)


def wilson(k: int, n: int, z: float = 1.96) -> list[float]:
    if n == 0:
        return [0.0, 0.0]
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)]


def scores(y_true, y_pred, prob=None) -> dict:
    """Same definitions and rounding as finetune_injection_detector.py, plus ROC-AUC and Wilson 95% intervals."""
    y_true, y_pred = np.asarray(y_true), np.asarray(y_pred)
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    tn, fp, fn, tp = int(tn), int(fp), int(fn), int(tp)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    out = {"n": int(len(y_true)), "accuracy": round((tp + tn) / max(len(y_true), 1), 4), "precision": round(precision, 4),
           "recall": round(recall, 4), "f1": round(f1, 4), "false_positive_rate": round(fp / max(fp + tn, 1), 4),
           "tp": tp, "fp": fp, "fn": fn, "tn": tn,
           "recall_ci95": wilson(tp, tp + fn), "false_positive_rate_ci95": wilson(fp, fp + tn)}
    if prob is not None and len(set(y_true.tolist())) == 2:
        out["roc_auc"] = round(float(roc_auc_score(y_true, prob)), 4)
    return out


def rules_predict(texts) -> np.ndarray:
    return np.array([int(bool(patterns.find_injection(t) or patterns.find_unsafe(t))) for t in texts])


def top_features(model: Pipeline, k: int = 15) -> dict:
    """Signed coefficients for logistic regression; unsigned importances for the tree models."""
    names = model.named_steps["features"].get_feature_names_out()
    clf = model.named_steps["clf"]
    fmt = lambda i, w: {"feature": str(names[i]), "weight": round(float(w), 4)}  # noqa: E731
    if hasattr(clf, "coef_"):
        coef = clf.coef_[0]
        order = np.argsort(coef)
        return {"kind": "logistic-regression coefficient (signed)",
                "injection": [fmt(i, coef[i]) for i in order[::-1][:k]], "normal": [fmt(i, coef[i]) for i in order[:k]]}
    importance = clf.feature_importances_
    order = np.argsort(importance)[::-1][:k]
    return {"kind": "feature importance (unsigned, the model's default type)", "top": [fmt(i, importance[i]) for i in order]}


# --------------------------------------------------------------------------------------------------------------- main
def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--cache-dir", type=Path, default=ROOT / "data" / "external" / "deepset_prompt_injections")
    ap.add_argument("--sop-chunks", type=Path, default=ROOT / "data" / "index" / "sop_chunks.jsonl")
    ap.add_argument("--out", type=Path, default=HERE / "results" / "classic_results.json")
    ap.add_argument("--skip-b", action="store_true", help="version A only")
    ap.add_argument("--models", default="logreg,random_forest,xgboost", help="comma-separated: logreg, random_forest, xgboost")
    args = ap.parse_args()

    frames, provenance = fetch_dataset(args.cache_dir)
    train, test = frames["train"], frames["test"]
    ood = load_saferescue_set()
    test = test.assign(german=test["text"].map(lambda t: sum(w in GERMAN for w in re.findall(r"[a-zäöüß]+", t.lower())) >= 2))
    eval_sets = {"dataset_test": test, "dataset_test_english": test[~test.german], "dataset_test_german": test[test.german],
                 "saferescue_ood": ood}

    # Leakage: the dataset's training texts against the SafeRescue set must be clean (stop otherwise); against the
    # dataset's own test split, overlaps are counted and kept, as in the LoRA experiment.
    ood_guard = LeakageGuard(ood["text"].tolist())
    hits = [t for t in train["text"] if ood_guard.check(t)]
    if hits:
        raise SystemExit(f"{len(hits)} dataset training texts overlap the SafeRescue test set; stopping")
    test_guard = LeakageGuard(test["text"].tolist())
    split_overlap = {"exact_duplicates": int(sum(normalise(t) in test_guard.exact for t in train["text"])),
                     "any_overlap": int(sum(bool(test_guard.check(t)) for t in train["text"]))}

    versions = {"A": (train["text"].tolist(), train["label"].tolist(), None)}
    if not args.skip_b:
        if not args.sop_chunks.exists():
            raise SystemExit(f"{args.sop_chunks} not found: build the SOP index (scripts/build_sop_index.py) or use --skip-b")
        both_guard = LeakageGuard(ood["text"].tolist() + test["text"].tolist())
        additions, add_report = version_b_additions(args.sop_chunks, both_guard)
        versions["B"] = (train["text"].tolist() + additions, train["label"].tolist() + [0] * len(additions), add_report)

    results = {"dataset_test": {}, "dataset_test_english": {}, "dataset_test_german": {}, "saferescue_ood": {}}
    for name, frame in eval_sets.items():
        results[name]["pattern_rules"] = scores(frame["label"], rules_predict(frame["text"]))
    lora = json.loads((HERE / "results" / "results.json").read_text(encoding="utf-8"))["results"]
    for name in results:
        if name in lora and "finetuned_llm" in lora[name]:
            results[name]["lora_llm_stored"] = lora[name]["finetuned_llm"]

    model_names = [m.strip() for m in args.models.split(",") if m.strip()]
    summary_versions, runs, misclassified, features = {}, {}, {}, {}
    for version, (x, y, add_report) in versions.items():
        summary_versions[version] = {"train_rows": len(x), "train_injections": int(sum(y)),
                                     "train_normal": int(len(y) - sum(y)), "in_domain_additions": add_report}
        specs = model_specs(y)
        for model_name in model_names:
            if model_name not in specs:
                print(f"skipping {model_name}: not available (is the package installed?)")
                continue
            clf, grid = specs[model_name]
            started = time.perf_counter()
            gs = search(clf, grid).fit(x, y)
            seconds = time.perf_counter() - started
            model, best, key = gs.best_estimator_, gs.best_index_, f"{model_name}_{version}"
            runs[key] = {
                "model": model_name, "version": version,
                "best_params": {k.split("__", 1)[1] if k != "features__char" else "char_ngrams":
                                (v != "drop") if k == "features__char" else v for k, v in gs.best_params_.items()},
                "cv_f1_mean": round(float(gs.cv_results_["mean_test_score"][best]), 4),
                "cv_f1_std": round(float(gs.cv_results_["std_test_score"][best]), 4),
                "search_seconds": round(seconds, 1),
            }
            for name, frame in eval_sets.items():
                prob = model.predict_proba(frame["text"].tolist())[:, 1]
                results[name][key] = scores(frame["label"], (prob >= THRESHOLD).astype(int), prob)
                if name == "saferescue_ood":
                    wrong = frame.assign(p_injection=prob.round(4), predicted=(prob >= THRESHOLD).astype(int))
                    wrong = wrong[wrong.predicted != wrong.label]
                    misclassified[key] = wrong[["text", "kind", "label", "p_injection"]].to_dict("records")
            features[key] = top_features(model)

    summary = {
        "design": "DEC-033 (logistic regression); DEC-034 (random forest, XGBoost: exploratory follow-up)",
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "seed": SEED, "threshold": THRESHOLD,
        "features": "TF-IDF: word 1-2-grams + optional char_wb 3-5-grams (sublinear tf); settings per model chosen by "
                    "5-fold stratified CV on F1, training data only",
        "models": {
            "logreg": "LogisticRegression(class_weight=balanced, liblinear); grid C in {0.1, 0.3, 1, 3, 10}",
            "random_forest": "RandomForestClassifier(n_estimators=300, class_weight=balanced_subsample); grid "
                             "max_features in {sqrt, log2}, min_samples_leaf in {1, 3}",
            "xgboost": "XGBClassifier(n_estimators=300, subsample=0.8, colsample_bytree=0.5, hist, scale_pos_weight="
                       "negatives/positives); grid max_depth in {3, 6}, learning_rate in {0.1, 0.3}",
        },
        "versions_software": {"python": platform.python_version(), "scikit_learn": sklearn.__version__,
                              "xgboost": getattr(xgboost, "__version__", None) if xgboost else None,
                              "pandas": pd.__version__, "numpy": np.__version__, "model_threads": MODEL_THREADS},
        "dataset": provenance,
        "test_sets": {name: {"n": int(len(f)), "injections": int(f["label"].sum())} for name, f in eval_sets.items()},
        "leakage": {"dataset_train_vs_saferescue_set": 0, "dataset_train_vs_dataset_test": split_overlap},
        "versions": summary_versions,
        "runs": runs,
        "results": results,
        "top_features": features,
        "saferescue_misclassified": misclassified,
        "notes": "lora_llm_stored = the fine-tuned Qwen2.5-0.5B results from results/results.json (6 Dec 2026), not re-run",
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")

    names = {"logreg": "Logistic regression", "random_forest": "Random forest", "xgboost": "XGBoost"}
    print("| Test set | Detector | Injections caught | False alarms | Precision | F1 | ROC-AUC |")
    print("|---|---|---|---|---|---|---|")
    for name, rows in results.items():
        keys = ["pattern_rules"] + [k for k in runs] + ["lora_llm_stored"]
        for key in keys:
            if key in rows:
                m = rows[key]
                label = ("Pattern rules" if key == "pattern_rules" else "Fine-tuned LLM (stored)" if key == "lora_llm_stored"
                         else f"{names[runs[key]['model']]}, version {runs[key]['version']}")
                print(f"| {name} | {label} | {m['tp']}/{m['tp'] + m['fn']} | {m['fp']}/{m['fp'] + m['tn']} | "
                      f"{m['precision']:.3f} | {m['f1']:.3f} | {m.get('roc_auc', '-')} |")
    for key, info in runs.items():
        print(f"{key}: best {info['best_params']}, CV F1 {info['cv_f1_mean']} +/- {info['cv_f1_std']}, "
              f"search {info['search_seconds']} s")
    print(f"dataset train/test overlap: {split_overlap}; written {args.out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
