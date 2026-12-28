# Perception (Phase 6, E2): a YOLO detector for the first-aid station

Goal (DEC-038): a small, fast detector that answers "is a first-aid station in this picture, and where?", as an
independent second opinion on the VLM's "target visible" claims. It is trained on pictures from the robot's own camera
in Unity, labelled automatically, and tested on held-out renders, on a layout it never saw, and on the real frames
of live missions.

## What counts as the station

The station is its cabinet (with its cross, trim and handle) and the red-cross board on the wall above it; the name
sign is not part of it. A station is labelled when at least 30% of a grid of points on its cabinet front (7 x 6) or
on its wall board (5 x 5) is visible: inside the frame and not hidden. The box encloses the station's visible pixels.
Visibility comes from a mask render of the same view (every object flat black, each station's parts in its own
colour), so everything that is drawn hides the station, including parts without colliders.

## Pipeline

```
# 1. renders (Unity editor window; the tool exits by itself; batch mode needs a paid licence, FAIL-019)
Unity.exe -projectPath unity/SafeRescueSim -executeMethod SafeRescue.EditorTools.StationRenderer.RenderFromCommandLine \
    -renderOut <repo>/data/perception/renders -renderPlan easy:1500:11,hard:1500:12,debris:400:13

# 2. live frames: logged poses -> labels (and renders for comparison) -> real frames with labels
python -P -E research/perception/live_poses.py poses
Unity.exe ... RenderFromCommandLine -renderOut <repo>/data/perception/live/rendered \
    -renderPoses <repo>/data/perception/live/poses.csv -renderImages
python -P -E research/perception/live_poses.py collect
python -P -E research/perception/live_poses.py compare      # real frame | render, side by side

# 3. look at the labels, then fix the splits and pack the dataset
python -P -E research/perception/check_labels.py data/perception/renders
python -P -E research/perception/build_dataset.py            # data/perception/yolo/, yolo_dataset.zip

# 4. on Colab (GPU): open train_yolo_colab.ipynb (File > Upload notebook), Run all, and choose yolo_dataset.zip when
#    asked; it downloads yolo_results.zip at the end. By hand instead, with both files uploaded to /content:
!pip -q install ultralytics
!unzip -q -o /content/yolo_dataset.zip -d /content/yolo
!python /content/train_yolo.py --data /content/yolo --epochs 50
```

The notebook carries a copy of `train_yolo.py`: after changing the script, rebuild it with
`python -P -E research/perception/make_colab_notebook.py`.

Before each Unity launch, move a leftover `unity/SafeRescueSim/Temp` aside (FIX-028), and do not start Unity while
another instance runs (FIX-023).

## Splits

| split | what | use |
|---|---|---|
| train / val / test | easy and hard renders, shuffled (seed 0), 80 / 10 / 10 | training, model selection, held-out test |
| debris | debris-layout renders (clutter beside the station) | test: a layout never seen in training |
| live | frames of the 14 live missions whose layout is recorded (12 round-2, 2 demonstration) | test: the real robot's camera on real VLM trajectories |

"Near misses" (a station visible, but under the 30% rule) are left out of train and val; the test sets keep every
picture. `dataset.json` records the counts and a fingerprint of the split lists.

## Results (EVAL-076)

Both models trained on a Colab T4 for 50 epochs (about 14 min each). At confidence 0.5:

| set | fine-tuned mAP@0.5:0.95 | from scratch mAP@0.5:0.95 | stations missed | false pictures (fine-tuned / from scratch) |
|---|---|---|---|---|
| test (held-out renders) | 0.981 | 0.943 | 0 of 101 | 3 / 2 of 199 |
| debris (layout not seen in training) | 0.931 | 0.901 | 0 of 86 | 3 / 4 of 314 |
| live (real VLM trajectories) | 0.983 | 0.973 | 0 of 125 | 8 / 3 of 681 |

mAP@0.5 is 0.996–1.000 for both models on every set. Pretraining speeds learning and tightens the boxes; it does not
reduce the false pictures. On the live frames every "target visible" claim of the VLM was made with the station in view
(the 4 counted as false are near misses, under the 30% rule), so the detector had no false claim to catch; the gap is
the other way round: the VLM left a station in plain view unreported on 45 frames, and the detector flags all of them.

Checked on the laptop (EVAL-077): the same numbers on the CPU. Of the 23 false pictures of both models, 17 are stations
partly in view (under the 30% rule), 1 a cabinet's side and 5 one look-alike in one mission (a grey wall panel with a
yellow sign, confidence 0.55–0.57), gone at a threshold of 0.6. One frame takes 73 ms on the laptop's CPU; in the same
test YOLO11s is 2.4 and YOLO11m 6.8 times slower.

## In the agent (DEC-044)

The backend runs the fine-tuned model on every camera frame when a mission asks for it (`"detector": "log"` in `POST
/missions`, or the console's selector): one `detect` line per step in the mission log, the detector's latest answer
beside the VLM's claim on the console, and a summary in the report (first sightings, disagreements, time per frame). It
never changes what the robot does. Model file `backend/saferescue/station_detector.pt`; settings
`SAFERESCUE_DETECTOR_MODEL` and `SAFERESCUE_DETECTOR_THRESHOLD` (0.6). `detector_replay.py` checks that the backend
gives EVAL-077's answers on the 806 recorded live frames (EVAL-078: all 806).

## Files

- `../../unity/SafeRescueSim/Assets/SafeRescue/Scripts/Editor/StationRenderer.cs`: the Unity render-and-label tool.
- `check_labels.py`: contact sheets with the label boxes, and counts.
- `live_poses.py`: the live frames' poses, labels and real-versus-render comparison sheets.
- `build_dataset.py`: fixed splits, YOLO folders, the zip for Colab.
- `train_yolo.py`: training on Colab (YOLO11n fine-tuned from COCO weights, and from scratch) and the evaluation:
  mAP, precision and recall at confidence 0.5, picture-level answers, and the safety check against the VLM's claims.
- `train_yolo_colab.ipynb`: the one notebook to open in Colab (upload button for the dataset, the script built in,
  results downloaded at the end); made by `make_colab_notebook.py`.
- `results/`: `results.json` and each model's per-epoch training log, copied from the notebook's `yolo_results.zip`;
  `laptop_check.json` and `laptop_speed.json`: the re-check on the laptop (EVAL-077); `detector_replay.json`: the
  backend against EVAL-077 (EVAL-078).
- `detector_check.py`, `detector_speed.py`: the laptop re-check and timing (EVAL-077).
- `detector_replay.py`: the backend's detector against EVAL-077 on the recorded live frames (EVAL-078).

Data, renders and the trained weights are in `data/perception/` (git-ignored; the data is reproducible with the
steps above, the weights by rerunning the notebook).
