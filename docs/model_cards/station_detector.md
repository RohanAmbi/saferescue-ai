# Model card: station detector (YOLO11n, fine-tuned)

**Records:** DEC-038, DEC-043, DEC-044 (design and use in the agent); EVAL-075 (data), EVAL-076 (training and
evaluation), EVAL-077 (laptop check), EVAL-078 (in the agent, offline), EVAL-079 (live).

## Model
- Ultralytics YOLO11n (2.6 M parameters, 6.4 GFLOPs), fine-tuned from the COCO weights `yolo11n.pt` for one class,
  `first_aid_station` (DEC-038, EVAL-077).
- Weights: `backend/saferescue/station_detector.pt`, 5,492,442 bytes, sha256 `bd1bc536…8273c04` (DEC-044).
- Input: one robot-camera frame (JPEG) at 640 px. Output: boxes with confidences; "station in view" when the top
  confidence is at least 0.6 (setting `detector_threshold`, DEC-044).
- Trained with ultralytics 8.4.262 and PyTorch 2.14.1+cu130 on Colab (EVAL-076); runs on the laptop's CPU with the same
  ultralytics and PyTorch 2.9.1 (EVAL-077).

## Intended use
- A second opinion beside the vision-language model (VLM): the agent records the detector's answer at every step next
  to the VLM's "target visible" claim, in the log, the report and the console (DEC-044).
- Logging only: it never stops, holds or steers the robot. Off by default in the API; the console starts it at "log".
- Out of scope: steering the robot or hinting to the VLM (a possible later step, DEC-044), other objects such as
  obstacles (DEC-038), real-world photographs (EVAL-076).

## Training data (EVAL-075)
- Unity renders from the robot's camera, labelled automatically from a mask render (the Unity tool `StationRenderer`):
  the station is the cabinet plus the red-cross board; it is labelled when at least 30% of either is visible, and the
  box covers the visible pixels (DEC-038).
- Renders: easy layout 1,500, hard 1,500, debris 400. Splits: train 2,348 pictures (739 with a station), validation 292
  (97), test 300 (101), debris 400 (86; a layout not seen in training), live 806 (125; real frames from 14 live
  missions, labelled from the logged robot poses). 60 near misses were left out of training and validation.

## Training (EVAL-076)
50 epochs, 640 px, batch 16, seed 0, deterministic, default augmentations, best validation epoch kept; Colab Tesla T4,
27-12-2026; 13.6 minutes of training (13.9 minutes with set-up).

## Evaluation (EVAL-076, confidence 0.5)
| Test set | mAP@0.5 | mAP@0.5:0.95 | Box precision / recall | False / missed pictures |
|---|---|---|---|---|
| Test renders (300) | 0.999 | 0.981 | 0.924 / 0.960 | 3 / 0 |
| Debris layout (400, unseen in training) | 0.999 | 0.931 | 0.966 / 1.000 | 3 / 0 |
| Live frames (806) | 1.000 | 0.983 | 0.940 / 1.000 | 8 / 0 |

- The laptop reproduced Colab's numbers exactly. Over the three sets, false and missed pictures were 14 / 0 at
  confidence 0.5, 9 / 1 at 0.6 (the threshold used), 7 / 2 at 0.7 (EVAL-077).
- On the recorded live frames the VLM left a station in plain view unreported on 45 frames; the detector flagged all
  45 (EVAL-076).
- In the agent: the backend's detector gave the evaluated answers on all 806 live frames (EVAL-078). Live on
  28-12-2026 it answered on all 108 frames without an error and saw the station one step before the VLM claimed it
  (EVAL-079).
- Time per frame: median 73 ms on the laptop's CPU (EVAL-077); 86 ms in the backend's replay (EVAL-078; the gap was not
  investigated); 233–470 ms live, sharing the CPU with Unity (EVAL-079).

## Limitations
- One station design, Unity frames only (EVAL-075, EVAL-076).
- It cannot tell the old, superseded station (hard layout, Room A) from the target (DEC-044).
- A look-alike, a grey wall panel with a sign that is absent from the training data, scored 0.55–0.57 in one live
  mission (EVAL-077). The 0.6 threshold removes it, but was chosen on the test sets (DEC-044).
- 17 of the 23 false pictures are stations partly in view, under the 30% labelling rule (EVAL-077).
- One training run per model; the live frames come from 14 missions and are not independent (EVAL-076). Its live
  answers were checked by eye on 3 frames only (EVAL-079).

## Safety notes
- The weights file is a pickle, so loading it runs code; it comes from the owner's own Colab run (DEC-044).
- ultralytics runs offline (`YOLO_OFFLINE=1`) with usage reporting off (EVAL-077).

## Reproduce
From `research/perception/README.md`: render and label with `StationRenderer` in Unity; `live_poses.py` (labels for live
frames), `check_labels.py`, `build_dataset.py`; train on Colab with `train_yolo_colab.ipynb` (or
`python train_yolo.py --data <dataset> --epochs 50`); check with `detector_check.py`, `detector_speed.py` and
`detector_replay.py`. The data (`data/perception/`) is git-ignored and rebuilt by these steps.
