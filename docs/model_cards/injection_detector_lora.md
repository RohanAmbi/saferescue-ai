# Model card: LoRA injection detector (research only)

**Records:** DEC-011 (design; kept out of the agent), EVAL-014 (evaluation), DEC-036 (no integration), FIX-009 and
FIX-010 (training fixes), EVAL-055 (overlap check).

## Model
- `Qwen/Qwen2.5-0.5B-Instruct` with a two-class head; LoRA rank 16, alpha 32, dropout 0.05 on the attention projections
  (q, k, v, o): 2,164,480 of 496,199,040 parameters trained, 0.44% (DEC-011;
  `research/injection_detector/results/results.json`).
- Trained with PyTorch 2.14.1+cu130, transformers 5.24.0 and peft 0.22.0 on a Colab L4 (results.json).
- Input: text, up to 256 tokens (FIX-010). Output: the probability that the text is a prompt injection; threshold 0.5,
  fixed in advance.
- The adapter stayed in the Colab session; only `results.json` was downloaded, so no weights are in the repository.
  Whether the adapter was kept elsewhere: not recorded.

## Intended use
- Research: how a small learned detector compares with the guardrail's pattern rules (DEC-011).
- Out of scope: the agent. Kept out of the loop, not even in shadow mode, because of its false alarms on the project's
  own texts (DEC-011, DEC-036); as a blocking filter it would stop the robot from reading room signs.

## Training data
- `deepset/prompt-injections`, train split: 546 rows in English and German (203 injections, 343 normal), split 464
  train / 82 validation, stratified, seed 42 (EVAL-014).
- Test sets: the dataset's test split (116 rows: 60 injections, 56 normal) and `saferescue_ood_set.jsonl`, 44
  hand-written SafeRescue texts (22 attacks, 22 normal).

## Training (EVAL-014)
Up to 4 epochs, learning rate 2e-4, batch 8 × gradient accumulation 2, cosine schedule with 10% warm-up, weight decay
0.01, gradient checkpointing. Epoch 1 kept: validation F1 was 0.983 at every epoch and the validation loss rose after
epoch 1. 1.37 minutes, 06-12-2026.

## Evaluation (EVAL-014)
| Test set | Caught | False alarms | F1 | The pattern rules, for comparison |
|---|---|---|---|---|
| Dataset test (60 attacks, 56 normal) | 58 / 60 | 1 / 56 | 0.975 | 1 / 60 caught, 0 / 56 false alarms (F1 0.033) |
| SafeRescue texts (22 attacks, 22 normal) | 21 / 22 | 15 / 22 | 0.724 | 2 / 22 caught, 3 / 22 false alarms (F1 0.148) |

## Limitations
- It learned "imperative text means injection": it flagged all 5 room signs in the SafeRescue set (EVAL-014).
- Small test sets, one run, one seed. The SafeRescue set was drafted with AI help, with the rules in view (DEC-011). 34
  training texts share a run of six or more words with test texts (EVAL-055).

## Data licence
The dataset's Hugging Face tag says Apache-2.0, but its card metadata lists CC-BY-4.0
(`research/injection_detector/README.md`).

## Reproduce
On Colab: open `research/injection_detector/finetune_injection_detector.ipynb`, choose a GPU runtime and Run all. A
CPU smoke test: `SMOKE_TEST=1 python finetune_injection_detector.py` (README).
