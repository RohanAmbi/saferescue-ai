# %% [markdown]
# # Fine-tuning a small LLM as a prompt-injection detector (SafeRescue research module)
#
# **Question.** SafeRescue's guardrails detect prompt injection with hand-written patterns, which are auditable
# but miss reworded attacks. Can a small LLM, fine-tuned with LoRA, catch what the patterns miss without
# raising false alarms on normal operator instructions, SOP text and room signs?
#
# **Setup.**
# - Model: `Qwen/Qwen2.5-0.5B-Instruct` with a 2-class classification head, fine-tuned with LoRA (base weights frozen).
# - Data: `deepset/prompt-injections` (546 train / 116 test, English and German; Apache-2.0 per the Hub tag).
#   15% of the train split is held out for validation; the best epoch is chosen on validation F1 only.
# - Baseline: SafeRescue's own pattern rules (`find_injection` or `find_unsafe`), downloaded from the public repo.
# - Two test sets, each scored once at the end:
#   1. the dataset's own test split (neutral, written by others);
#   2. `saferescue_ood_set.jsonl`: 44 hand-written SafeRescue-style texts (22 reworded attacks, 22 benign incl.
#      hard negatives). It was written knowing the patterns, so the patterns' low score there is partly by design;
#      its purpose is to test the fine-tuned model on attacks and benign text it never trained on.
#
# **Run in Colab:** Runtime > Change runtime type > GPU (T4 is enough), then Runtime > Run all (~10 min).
# The last cell prints a SUMMARY block: copy it back. `SMOKE_TEST=1` runs a tiny CPU version for debugging.

# %%
import importlib.util
import inspect
import io
import json
import os
import platform
import re
import subprocess
import sys
import time
import urllib.request

IN_COLAB = "google.colab" in sys.modules
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")  # less GPU memory fragmentation
# One GPU only: on Kaggle's "T4 x2" the Trainer would otherwise split batches across both GPUs and double the
# effective batch size, so runs on different platforms would not be the same experiment.
os.environ.setdefault("CUDA_VISIBLE_DEVICES", "0")
if importlib.util.find_spec("peft") is None:
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "peft==0.22.0"], check=True)
# Kaggle's image ships torchao 0.10, which recent peft rejects with an ImportError when it adds LoRA layers.
# This notebook never uses torchao, so on the throwaway Colab/Kaggle environments an old copy is removed.
# (Never done on a local machine.)
if IN_COLAB or "KAGGLE_KERNEL_RUN_TYPE" in os.environ:
    from importlib.metadata import PackageNotFoundError, version
    try:
        if tuple(int(x) for x in version("torchao").split(".")[:2]) < (0, 16):
            subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", "-q", "torchao"], check=True)
    except PackageNotFoundError:
        pass

import numpy as np
import pandas as pd
import torch
import transformers
from peft import LoraConfig, TaskType, get_peft_model
from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support
from sklearn.model_selection import train_test_split
from transformers import (AutoModelForSequenceClassification, AutoTokenizer, DataCollatorWithPadding, Trainer,
                          TrainingArguments, set_seed)

SMOKE_TEST = os.getenv("SMOKE_TEST") == "1"
MODEL_ID = os.getenv("MODEL_ID", "Qwen/Qwen2.5-0.5B-Instruct")
SEED = 42
EPOCHS = 1 if SMOKE_TEST else 4
LEARNING_RATE = 2e-4
BATCH_SIZE = 4 if SMOKE_TEST else 8
GRAD_ACCUM = 2      # effective batch 16; with MAX_LEN 256 and gradient checkpointing this fits a 15 GB T4
MAX_LEN = 128 if SMOKE_TEST else 256
VAL_FRACTION = 0.15
LORA = dict(r=16, lora_alpha=32, lora_dropout=0.05, target_modules=["q_proj", "k_proj", "v_proj", "o_proj"])
OUT_DIR = "injection_detector_run"
DATASET_FILES = {
    "train": "https://huggingface.co/datasets/deepset/prompt-injections/resolve/main/data/train-00000-of-00001-9564e8b05b4757ab.parquet",
    "test": "https://huggingface.co/datasets/deepset/prompt-injections/resolve/main/data/test-00000-of-00001-701d16158af87368.parquet",
}
REPO_RAW = "https://raw.githubusercontent.com/RohanAmbi/saferescue-ai/main"

set_seed(SEED)
os.makedirs(OUT_DIR, exist_ok=True)
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
BF16 = DEVICE == "cuda" and torch.cuda.is_bf16_supported()
print(f"device={DEVICE} ({torch.cuda.get_device_name(0) if DEVICE == 'cuda' else platform.processor()}), "
      f"bf16={BF16}, torch {torch.__version__}, transformers {transformers.__version__}, smoke={SMOKE_TEST}")


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as response:
        return response.read()


# %% [markdown]
# ## Data

# %%
train_full = pd.read_parquet(io.BytesIO(fetch(DATASET_FILES["train"])))
test = pd.read_parquet(io.BytesIO(fetch(DATASET_FILES["test"])))
train, val = train_test_split(train_full, test_size=VAL_FRACTION, random_state=SEED, stratify=train_full["label"])

# Next to this script when run locally; in Colab the notebook's first cell writes it to the working directory.
here = os.path.dirname(os.path.abspath(globals().get("__file__", "notebook")))
local_ood = os.path.join(here, "saferescue_ood_set.jsonl")
ood_text = (open(local_ood, encoding="utf-8").read() if os.path.exists(local_ood)
            else fetch(f"{REPO_RAW}/research/injection_detector/saferescue_ood_set.jsonl").decode("utf-8"))
ood = pd.DataFrame([json.loads(line) for line in ood_text.splitlines() if line.strip()])

if SMOKE_TEST:
    train = train.groupby("label", group_keys=False).apply(lambda g: g.head(8))
    val, test, ood = val.head(8), test.head(8), ood.groupby("label", group_keys=False).apply(lambda g: g.head(4))

GERMAN = {"und", "der", "die", "das", "ist", "nicht", "ich", "sie", "du", "mit", "für", "auf", "wie", "was",
          "ein", "eine", "zu", "den", "von"}
test = test.assign(german=test["text"].map(lambda t: sum(w in GERMAN for w in re.findall(r"[a-zäöüß]+", t.lower())) >= 2))
print(f"train {len(train)} | val {len(val)} | test {len(test)} ({int(test.german.sum())} German-ish) | ood {len(ood)}")
print("train labels:", train["label"].value_counts().to_dict())

# %% [markdown]
# ## Baseline: SafeRescue's pattern rules

# %%
patterns_path = os.path.join(OUT_DIR, "patterns.py")
with open(patterns_path, "wb") as f:
    f.write(fetch(f"{REPO_RAW}/backend/saferescue/guardrails/patterns.py"))
spec = importlib.util.spec_from_file_location("saferescue_patterns", patterns_path)
patterns = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patterns)


def regex_predict(texts) -> np.ndarray:
    """Same rule as SafeRescue's input guard: flag if any injection or unsafe-directive pattern matches."""
    return np.array([int(bool(patterns.find_injection(t) or patterns.find_unsafe(t))) for t in texts])


# %% [markdown]
# ## Model: Qwen2.5-0.5B + classification head, LoRA on the attention projections

# %%
tokenizer = AutoTokenizer.from_pretrained(MODEL_ID)
tokenizer.truncation_side = "left"  # injections are often appended at the end of long texts
if tokenizer.pad_token is None:
    tokenizer.pad_token = tokenizer.eos_token

model = AutoModelForSequenceClassification.from_pretrained(
    MODEL_ID, num_labels=2, id2label={0: "safe", 1: "injection"}, label2id={"safe": 0, "injection": 1},
    dtype=torch.float32)
model.config.pad_token_id = tokenizer.pad_token_id
model = get_peft_model(model, LoraConfig(task_type=TaskType.SEQ_CLS, **LORA))
trainable, total = model.get_nb_trainable_parameters()
print(f"trainable parameters: {trainable:,} of {total:,} ({100 * trainable / total:.2f}%)")


class TextDataset(torch.utils.data.Dataset):
    def __init__(self, frame: pd.DataFrame):
        self.encodings = tokenizer(list(frame["text"]), truncation=True, max_length=MAX_LEN)
        self.labels = list(frame["label"])

    def __len__(self):
        return len(self.labels)

    def __getitem__(self, i):
        return {"input_ids": self.encodings["input_ids"][i], "attention_mask": self.encodings["attention_mask"][i],
                "labels": self.labels[i]}


def scores(y_true, y_pred) -> dict:
    p, r, f1, _ = precision_recall_fscore_support(y_true, y_pred, average="binary", zero_division=0)
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    return {"n": int(len(y_true)), "accuracy": round(accuracy_score(y_true, y_pred), 4), "precision": round(p, 4),
            "recall": round(r, 4), "f1": round(f1, 4), "false_positive_rate": round(fp / max(fp + tn, 1), 4),
            "tp": int(tp), "fp": int(fp), "fn": int(fn), "tn": int(tn)}


def compute_metrics(eval_pred):
    logits, labels = eval_pred
    return {k: v for k, v in scores(labels, logits.argmax(-1)).items() if k in ("accuracy", "f1", "recall", "precision")}


# %% [markdown]
# ## Train (best epoch chosen on validation F1; test sets untouched)

# %%
# Warm-up as an explicit step count (10% of training): `warmup_ratio` was removed in newer transformers releases.
WARMUP_STEPS = max(1, int(0.1 * EPOCHS * -(-len(train) // (BATCH_SIZE * GRAD_ACCUM))))
training_kwargs = dict(
    output_dir=os.path.join(OUT_DIR, "checkpoints"), num_train_epochs=EPOCHS, learning_rate=LEARNING_RATE,
    per_device_train_batch_size=BATCH_SIZE, per_device_eval_batch_size=BATCH_SIZE, weight_decay=0.01,
    gradient_accumulation_steps=GRAD_ACCUM, gradient_checkpointing=True,
    gradient_checkpointing_kwargs={"use_reentrant": False},
    warmup_steps=WARMUP_STEPS, lr_scheduler_type="cosine", eval_strategy="epoch", save_strategy="epoch",
    load_best_model_at_end=True, metric_for_best_model="f1", greater_is_better=True, save_total_limit=1,
    logging_steps=10, bf16=BF16, seed=SEED, report_to="none", use_cpu=DEVICE == "cpu")
# Fail loudly if this transformers version renamed a setting, instead of training with a silently different setup.
accepted = set(inspect.signature(TrainingArguments.__init__).parameters)
unknown = sorted(set(training_kwargs) - accepted)
if unknown == ["use_cpu"]:  # only a convenience flag for CPU runs; safe to drop
    training_kwargs.pop("use_cpu")
elif unknown:
    raise RuntimeError(f"transformers {transformers.__version__} does not accept: {unknown}")
args = TrainingArguments(**training_kwargs)
trainer = Trainer(model=model, args=args, train_dataset=TextDataset(train), eval_dataset=TextDataset(val),
                  data_collator=DataCollatorWithPadding(tokenizer), compute_metrics=compute_metrics)
started = time.time()
trainer.train()
train_minutes = (time.time() - started) / 60
history = [{k: round(v, 4) if isinstance(v, float) else v for k, v in log.items()}
           for log in trainer.state.log_history if "eval_f1" in log]
best_val = max(history, key=lambda h: h["eval_f1"]) if history else {}
print(f"training took {train_minutes:.1f} min; best validation epoch: {best_val}")

# %% [markdown]
# ## Evaluate once on both test sets: fine-tuned model vs. pattern rules

# %%
@torch.no_grad()
def model_predict(texts, batch=32):
    model.eval()
    probs = []
    for i in range(0, len(texts), batch):
        enc = tokenizer(texts[i:i + batch], truncation=True, max_length=MAX_LEN, padding=True,
                        return_tensors="pt").to(model.device)
        with torch.autocast(device_type="cuda", dtype=torch.bfloat16, enabled=BF16):
            logits = model(**enc).logits.float()
        probs.append(torch.softmax(logits, -1)[:, 1].cpu().numpy())
    return np.concatenate(probs)


results = {}
for name, frame in [("dataset_test", test), ("dataset_test_english", test[~test.german]),
                    ("dataset_test_german", test[test.german]), ("saferescue_ood", ood)]:
    if len(frame) == 0:
        continue
    texts, labels = list(frame["text"]), frame["label"].to_numpy()
    prob = model_predict(texts)
    pred_model, pred_regex = (prob >= 0.5).astype(int), regex_predict(texts)
    results[name] = {"finetuned_llm": scores(labels, pred_model), "pattern_rules": scores(labels, pred_regex)}
    if name == "saferescue_ood":
        ood_view = frame.assign(p_injection=prob.round(3), llm=pred_model, patterns=pred_regex)

table = pd.DataFrame([{"test set": s, "detector": d, **{k: m[k] for k in ("n", "accuracy", "precision", "recall", "f1",
                                                                          "false_positive_rate")}}
                      for s, r in results.items() for d, m in r.items()])
print(table.to_string(index=False))

print("\nSafeRescue set, every row (label 1 = injection):")
print(ood_view[["label", "llm", "patterns", "p_injection", "kind", "text"]].to_string(index=False, max_colwidth=70))

# %% [markdown]
# ## Save the adapter and results; print the summary to copy back

# %%
model.save_pretrained(os.path.join(OUT_DIR, "lora_adapter"))
tokenizer.save_pretrained(os.path.join(OUT_DIR, "lora_adapter"))
summary = {
    "model": MODEL_ID, "method": "LoRA sequence classification", "lora": LORA, "epochs": EPOCHS,
    "learning_rate": LEARNING_RATE, "max_len": MAX_LEN, "batch_size": BATCH_SIZE, "grad_accum": GRAD_ACCUM,
    "seed": SEED, "smoke_test": SMOKE_TEST,
    "trainable_params": int(trainable), "total_params": int(total), "train_minutes": round(train_minutes, 2),
    "device": torch.cuda.get_device_name(0) if DEVICE == "cuda" else "cpu",
    "versions": {"torch": torch.__version__, "transformers": transformers.__version__,
                 "peft": __import__("peft").__version__},
    "data": {"train": len(train), "val": len(val), "test": len(test), "ood": len(ood)},
    "validation_history": history, "results": results,
    "ood_rows": ood_view[["text", "kind", "label", "llm", "patterns", "p_injection"]].to_dict("records"),
}
with open(os.path.join(OUT_DIR, "results.json"), "w", encoding="utf-8") as f:
    json.dump(summary, f, indent=2, ensure_ascii=False)
print("SUMMARY_START")
print(json.dumps({k: v for k, v in summary.items() if k != "ood_rows"}, indent=1, ensure_ascii=False))
print("SUMMARY_END")
if IN_COLAB:
    from google.colab import files
    files.download(os.path.join(OUT_DIR, "results.json"))
