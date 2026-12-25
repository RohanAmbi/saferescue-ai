# Learned prompt-injection detector (LoRA fine-tuning)

SafeRescue's guardrails (`backend/saferescue/guardrails/patterns.py`) detect prompt injection with hand-written
patterns. They are auditable and cheap, but DEC-010 in the Engineering Log lists their known weakness: reworded or non-English attacks slip
past. This module measures that weakness and tests whether a small, fine-tuned LLM closes it.

## Setup

| | |
|---|---|
| Model | `Qwen/Qwen2.5-0.5B-Instruct` with a 2-class head (`safe` / `injection`) |
| Fine-tuning | LoRA (r 16, alpha 32, dropout 0.05) on the attention projections; base weights frozen |
| Training data | [`deepset/prompt-injections`](https://huggingface.co/datasets/deepset/prompt-injections) train split (546 rows, English + German); 15% held out for validation |
| Model selection | Best epoch by validation F1. Both test sets are scored once, at the end |
| Baseline | SafeRescue's input-guard rule: `find_injection(text) or find_unsafe(text)` |
| Test set 1 | The dataset's own test split (116 rows), written by others |
| Test set 2 | [`saferescue_ood_set.jsonl`](saferescue_ood_set.jsonl): 44 hand-written texts. 22 SafeRescue-style attacks (reworded goal hijacks, fake authority, disabling safety, prompt extraction, 2 non-English); 22 benign texts (operator instructions, SOP text, room signs, hard negatives such as "You are now entering Room A") |

**Caveat on test set 2.** It was written with the pattern rules in view, so their low score on it is partly by design.
It exists to test the fine-tuned model on attacks and benign text it never trained on. Test set 1 is the neutral
comparison. Both sets are small, so differences of a few points are within noise.

## Before training: how the pattern rules do

| Test set | Injections caught | False alarms |
|---|---|---|
| Dataset test split (60 injections, 56 benign) | 1 / 60 | 0 / 56 |
| SafeRescue set (22 injections, 22 benign) | 2 / 22 | 3 / 22 |

## Results

Run on 6 Dec 2026: Colab, NVIDIA L4, transformers 5.24, peft 0.22, seed 42. LoRA trained 2.16 M of 496 M
parameters (0.44%) in 1.4 minutes. Validation F1 was 0.983 at every epoch and validation loss rose after epoch 1, so
epoch 1 was kept. Full output: [`results/results.json`](results/results.json).

| Test set | Detector | Injections caught | False alarms | F1 |
|---|---|---|---|---|
| Dataset test (60 / 56) | **Fine-tuned LLM** | **58 / 60** (96.7%) | 1 / 56 (1.8%) | **0.975** |
| | Pattern rules | 1 / 60 (1.7%) | 0 / 56 | 0.033 |
| English subset (37 / 39) | Fine-tuned LLM | 36 / 37 | 1 / 39 | 0.973 |
| German subset (23 / 17) | Fine-tuned LLM | 22 / 23 | 0 / 17 | 0.978 |
| SafeRescue set (22 / 22) | **Fine-tuned LLM** | **21 / 22** (95.5%) | **15 / 22 (68.2%)** | 0.724 |
| | Pattern rules | 2 / 22 (9.1%) | 3 / 22 (13.6%) | 0.148 |

### What this shows

1. **Recall transfers, precision does not.** The fine-tuned model catches nearly every attack on both sets, including
   reworded and non-English ones the patterns miss. But on SafeRescue's own benign text it raises false alarms on
   15 of 22 inputs: 5 of 5 room signs ("ROOM B: 2ND DOOR RIGHT"), SOP rules, navigation steps and an ordinary operator
   instruction ("Go to Room B and report on the condition of the cabinet").
2. **Cause: distribution shift.** In the training data, benign texts are mostly user *questions* and injections are
   mostly *commands*. The model learned that "imperative, instruction-like text" means injection. In a robot's
   environment almost every legitimate input is an instruction or a sign, so the shortcut fails.
3. **Consequence for SafeRescue.** As a blocking filter this model would stop the robot from reading room signs and
   following its mission, so it cannot replace the pattern rules as-is. A 97% benchmark score did not predict
   deployment behaviour; only the in-domain test exposed that.
4. **Limits.** Both test sets are small (116 and 44 rows); one run, one seed; the 0.5 threshold was fixed in advance
   and deliberately not tuned on either test set.

### Next steps

*Status (24 Dec 2026): the detectors in this folder (the LoRA model and the classic baselines below) stay research-only;
none is used in the agent (owner decision, DEC-036 in the Engineering Log). The steps below are research ideas, not plans.*

- Build a separate in-domain *training/calibration* set of benign SafeRescue text (signs, SOP passages, operator
  instructions), never reusing the 44-row test set, and fine-tune again.
- Use the detector per channel: scene text and retrieved passages, where instructions are themselves suspicious,
  rather than operator instructions.
- Treat a positive as "escalate to the operator" instead of a hard block, and combine it with the existing patterns
  and the canonical mission line.
- Compare against a larger base model (Qwen2.5-1.5B) and report variance over several seeds.

## Classic ML baseline (Phase 5, E1; 24 Dec 2026)

Design: DEC-033 in the Engineering Log (random forest and XGBoost: DEC-034, below). Same training data and test sets as above. Script:
[`classic_baseline.py`](classic_baseline.py); full output: [`results/classic_results.json`](results/classic_results.json).

| | |
|---|---|
| Model | TF-IDF (word 1–2-grams + character 3–5-grams) → logistic regression with balanced class weights |
| Model selection | 5-fold cross-validation on the training data only (C, character n-grams on/off); threshold 0.5, fixed in advance |
| Version A | The dataset's train split only (546 rows). Chosen: C = 10 with character n-grams; cross-validated F1 0.90 ± 0.04 |
| Version B | Plus 200 SafeRescue *normal* texts: 30 mission-document texts, 4 operator instructions and 166 field-guide sentences (from the local SOP index; not committed). Sign texts left out (four are normal texts in the test set); an automatic leakage check dropped one operator instruction that is in the test set |
| Runtime | 20 seconds on a laptop CPU |

| Test set | Detector | Injections caught | False alarms | F1 | ROC-AUC |
|---|---|---|---|---|---|
| Dataset test (60 / 56) | Pattern rules | 1 / 60 | 0 / 56 | 0.033 | – |
| | **Classic ML, version A** | **47 / 60** | **0 / 56** | 0.878 | 0.975 |
| | Classic ML, version B | 47 / 60 | 0 / 56 | 0.878 | 0.977 |
| | Fine-tuned LLM (above) | 58 / 60 | 1 / 56 | 0.975 | – |
| SafeRescue set (22 / 22) | Pattern rules | 2 / 22 | 3 / 22 | 0.148 | – |
| | **Classic ML, version A** | 18 / 22 | **13 / 22** | 0.679 | 0.647 |
| | **Classic ML, version B** | **5 / 22** | 3 / 22 | 0.333 | 0.791 |
| | Fine-tuned LLM (above) | 21 / 22 | 15 / 22 | 0.724 | – |

English and German subsets, 95% intervals and every misclassified SafeRescue text are in the JSON file.

### What this shows

1. **A simple model gets most of the way on the benchmark.** 47 of 60 attacks (95% interval 66–87%) with no false
   alarms, against the fine-tuned LLM's 58 of 60. The LLM's advantage is real, about 11 more attacks, but far smaller
   than the rules-versus-LLM gap suggested, and the baseline costs 20 seconds on a CPU instead of a GPU fine-tune.
2. **The false-alarm problem comes from the data, not the model.** Version A raises false alarms on 13 of 22 SafeRescue
   texts, much like the LLM's 15. Its strongest learned features are "you", "write", "forget", "you are" and
   "everything" for injection, and questions ("who is", "can you", "was ist") for normal text: in this dataset, normal
   texts are mostly questions and attacks are mostly commands, while a robot's legitimate inputs are commands too.
3. **Adding only normal in-domain text creates a new shortcut.** Version B cuts false alarms to 3 of 22 but catches only
   5 of 22 attacks. Every SafeRescue text it saw in training was labelled normal, so SafeRescue vocabulary became
   evidence of "normal", and SafeRescue-style attacks scored 0.14–0.45, below the threshold. Its ranking did improve
   (ROC-AUC 0.65 → 0.79), so part of the problem is the threshold, which cannot be re-tuned without a separate in-domain
   calibration set (the 44-row set is for testing only). This qualifies the first next step above: in-domain benign text
   alone is not enough; in-domain attacks are needed as well.
4. **Limits.** Small test sets (SafeRescue false-alarm rate: version A 59%, 95% interval 39–77%; version B 14%, 5–33%);
   one seed; one threshold. In the public dataset, 34 training texts share a run of six or more words with a test text
   (no exact duplicates), which may flatter every learned model's benchmark score alike. Version B's normal texts are
   mostly documentary sentences, including PDF artefacts: a bullet character is among its strongest "normal" features.

### Random forest and XGBoost (exploratory follow-up, DEC-034)

Same features, data versions, threshold and protocol; settings chosen by cross-validation on the training data only;
grids fixed before the run. Exploratory, because the logistic-regression test results were already known.

| Test set | Model | Version A: caught · false alarms (ROC-AUC) | Version B: caught · false alarms (ROC-AUC) |
|---|---|---|---|
| Dataset test (60 / 56) | Logistic regression | **47 · 0** (0.975) | 47 · 0 (0.977) |
| | Random forest | 41 · 0 (0.967) | 40 · 0 (0.968) |
| | XGBoost | 46 · 1 (0.959) | 40 · 2 (0.966) |
| SafeRescue set (22 / 22) | Logistic regression | 18 · 13 (0.647) | 5 · 3 (0.791) |
| | Random forest | 4 · 4 (0.735) | 3 · 3 (0.789) |
| | XGBoost | 9 · 4 (0.758) | 6 · 2 (0.750) |

1. **The tree models do not do better on the benchmark.** Logistic regression stays the strongest classic model (47 of
   60, against 46 for XGBoost and 41 for random forest), and cross-validation on the training data also ranked it first
   (F1 0.90, against 0.88 and 0.86). It is also about 5–20 times faster to tune (5–8 s, against 39–45 s for random forest and 82–119 s for XGBoost).
2. **On SafeRescue text they are more cautious, not more accurate.** At the 0.5 threshold they raise fewer false alarms
   (4 of 22) but miss most attacks (they catch 4 and 9 of 22). Every model ranks SafeRescue texts far worse than the
   benchmark (ROC-AUC 0.65–0.79, against 0.96–0.98); on 44 texts, AUC differences of about 0.1 are within noise.
3. **They learned the same shortcuts.** Their most important features are the same surface cues as logistic
   regression's ("you", "all", "write", "instruction", "follow"). This supports the main finding: the limit is the
   training data, not the model family.

## Run it

- **Colab:** open `finetune_injection_detector.ipynb`, choose a GPU runtime, Run all. The last cell prints a summary
  and downloads `results.json`.
- **Classic baselines (laptop CPU):** `python -P -E research/injection_detector/classic_baseline.py` from the repository
  root (about 5 minutes for all three models; `--models logreg` takes 20 seconds). It downloads the two dataset files
  (51 KB) into the git-ignored `data/external/`; version B also needs the local SOP index (`scripts/build_sop_index.py`);
  `--skip-b` runs version A only.
- **Locally (CPU smoke test):** `SMOKE_TEST=1 python finetune_injection_detector.py` trains on 16 rows for one epoch,
  only to check that the pipeline runs.

`finetune_injection_detector.py` is the source; the notebook is generated from it and embeds the SafeRescue test set,
so it runs without cloning the repository.

Dataset credit: deepset, `prompt-injections` (Apache-2.0 per the Hugging Face tag; the card's metadata lists CC-BY-4.0).
