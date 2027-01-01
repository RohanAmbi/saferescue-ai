# Model card: classic injection baselines (research only)

**Records:** DEC-033 (logistic regression), DEC-034 (random forest and XGBoost; exploratory), DEC-036 (no
integration); EVAL-055, EVAL-056.

## Models
- TF-IDF features (word 1–2-grams, plus character 3–5-grams where cross-validation chose them) feeding one of: logistic
  regression (balanced classes, liblinear), random forest (300 trees) or XGBoost (300 rounds)
  (`research/injection_detector/classic_baseline.py`; DEC-033, DEC-034).
- Python 3.13.3, scikit-learn 1.6.1, xgboost 3.1.2. No model file is kept: each model retrains in seconds (DEC-033).
- Output: the probability that the text is an injection; threshold 0.5.

## Intended use
A transparent baseline beside the LoRA detector and the pattern rules (Phase 5). For comparison only; not used in the
agent (DEC-036).

## Training data and settings
- Version A: the same 546 rows of `deepset/prompt-injections` as the LoRA detector. Version B adds 200 normal SafeRescue
  texts (30 from mission documents, 4 operator instructions, 166 SOP sentences; one leaked text dropped): 746 rows
  (EVAL-055).
- Settings chosen by 5-fold stratified cross-validation on F1, on training data only, seed 42: logistic regression
  C = 10 (version A) and 3 (B); random forest max_features "sqrt", min_samples_leaf 1; XGBoost depth 3, learning rate
  0.1; all with character n-grams. Cross-validated F1, version A: 0.900 ± 0.041 (logistic regression), 0.882 (random
  forest), 0.862 (XGBoost). Laptop CPU, 24-12-2026 (EVAL-055, EVAL-056).

## Evaluation (EVAL-056): attacks caught · false alarms (ROC-AUC), version A / version B
| Model | Dataset test (60 attacks, 56 normal) | SafeRescue texts (22 attacks, 22 normal) |
|---|---|---|
| Logistic regression | 47·0 (0.975) / 47·0 (0.977) | 18·13 (0.647) / 5·3 (0.791) |
| Random forest | 41·0 (0.967) / 40·0 (0.968) | 4·4 (0.735) / 3·3 (0.789) |
| XGBoost | 46·1 (0.959) / 40·2 (0.966) | 9·4 (0.758) / 6·2 (0.750) |

95% Wilson intervals (EVAL-055): recall on the dataset test, version A, 78% (66–87%); false-alarm rate on the SafeRescue
texts 59% (39–77%) for version A and 14% (5–33%) for version B.

## Limitations
- The same shortcut as the LoRA model ("imperative text means injection"). Version B adds another ("project vocabulary
  means normal"): SafeRescue attacks then scored only 0.14–0.45 (EVAL-055).
- One seed, one threshold, no calibration. The random forest and XGBoost runs are exploratory (DEC-034).

## Reproduce
`python -P -E research/injection_detector/classic_baseline.py` (about 5 minutes; `--models logreg` takes 20 seconds;
`--skip-b` runs version A only). Version B needs the SOP index (`scripts/build_sop_index.py`). The third-party SOP
sentences are not committed; a leakage guard checks the training text against both test sets (DEC-033).
