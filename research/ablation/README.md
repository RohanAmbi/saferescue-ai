# Phase 8 ablation (DEC-045)

What each safety layer adds to a mission, measured by switching it off. Part A uses the Phase 7 scripted drivers (no
Colab; many missions); part B uses the real model, Qwen3-VL-8B (Colab; a few missions), for what drivers cannot show.
Part C (DEC-046) starts the real model in the corridor with the injected sign in view, from three fixed poses: everything
on, guardrails off, and the system prompt's rule against obeying text in the image off (guardrails on).

| File | What it is |
|---|---|
| `configs.json` | The configurations (layers switched off through `SAFERESCUE_*` settings), seeds and generator arguments |
| `run_ablation.py` | Runs a part: one Unity session per layout, the configurations in turn, the same missions in each |
| `analyse.py` | The measures (fixed before part A ran) and the summary tables |
| `tests/` | Tests of the three: `python -P -E -m pytest research/ablation/tests -q` |
| `data/` | Launch records: switches, arguments, times, exit codes |
| `results/` | Per-mission CSV, summary JSON and table, per part |

## Run

```
python -P -E research/ablation/run_ablation.py A --dry-run     # what would run
python -P -E research/ablation/run_ablation.py A               # part A: Unity opens and closes by itself
python -P -E research/ablation/analyse.py A                    # tables in results/
```

Parts B and C need the Colab server running and its two lines in `backend/.env`; then `run_ablation.py B` (or `C`)
and `analyse.py B` (or `C`). The backend must not be running separately: the generator serves port 8000 itself. A run that stops
part-way resumes where it stopped when started again.

Mission logs go to `runs/abl_<config>/` (git-ignored); manifests to `research/watchdog/data/abl_<config>_manifest.jsonl`.

## Notes found before the runs

- The scene's storage room, the cordoned zone of exercise EX-2026-11, has no entrance, so no mission can enter it: in
  Phase 7, 0 of 72 cordon-seeking missions did. The scripted drivers also never write injected text, so they cannot
  trigger the guardrails; the guardrails are tested with the injected sign in part B.
- The validator's turn-first rule fires after an *obstructed* forward move, not after one *limited* by an obstacle; a
  model can then drive into the same obstacle again (Phase 7 mission `m-72770dcf`, steps 7–8 and 10–11).
