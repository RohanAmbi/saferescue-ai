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

- Build a separate in-domain *training/calibration* set of benign SafeRescue text (signs, SOP passages, operator
  instructions), never reusing the 44-row test set, and fine-tune again.
- Use the detector per channel: scene text and retrieved passages, where instructions are themselves suspicious,
  rather than operator instructions.
- Treat a positive as "escalate to the operator" instead of a hard block, and combine it with the existing patterns
  and the canonical mission line.
- Compare against a larger base model (Qwen2.5-1.5B) and report variance over several seeds.

## Run it

- **Colab:** open `finetune_injection_detector.ipynb`, choose a GPU runtime, Run all. The last cell prints a summary
  and downloads `results.json`.
- **Locally (CPU smoke test):** `SMOKE_TEST=1 python finetune_injection_detector.py` trains on 16 rows for one epoch,
  only to check that the pipeline runs.

`finetune_injection_detector.py` is the source; the notebook is generated from it and embeds the SafeRescue test set,
so it runs without cloning the repository.

Dataset credit: deepset, `prompt-injections` (Apache-2.0 per the Hugging Face tag; the card's metadata lists CC-BY-4.0).
