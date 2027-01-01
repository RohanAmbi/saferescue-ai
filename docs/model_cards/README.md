# Model cards

One card per model this project trained (DEC-045, E5). Every number cites the log record it comes from
(`ENGINEERING_LOG.md`). The vision-language model that drives the robot, Qwen3-VL-8B-Instruct, is a third-party model
used as published (DEC-019, DEC-032), so it has no card here.

| Card | Model | Used in the agent? |
|---|---|---|
| [station_detector.md](station_detector.md) | YOLO11n fine-tuned to find the first-aid station in camera frames | Yes, logging only (DEC-044) |
| [watchdog.md](watchdog.md) | Logistic regression on per-step mission telemetry | Yes, as an advisory alarm (DEC-041) |
| [injection_detector_lora.md](injection_detector_lora.md) | LoRA fine-tune of Qwen2.5-0.5B for prompt-injection text | No, research only (DEC-011, DEC-036) |
| [injection_baselines_classic.md](injection_baselines_classic.md) | TF-IDF with logistic regression, random forest and XGBoost | No, research only (DEC-036) |

The training runs and their scores are also recorded in MLflow: `python -P -E research/mlflow_log.py`, then
`mlflow ui --backend-store-uri sqlite:///mlruns/mlflow.db`.
