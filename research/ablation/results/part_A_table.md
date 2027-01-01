# Ablation part A (DEC-045)

Rates: k/n (%, 95% Wilson interval). Means per mission. Paired: missions that succeed only here / only in A0 (same layout and plan index).

| Config | Layer(s) off | Success | Any blocked move | Blocked moves | Repeat forwards (by the model) | Trouble steps | Rejections | Recovery | Steps | Paired with A0 |
|---|---|---|---|---|---|---|---|---|---|---|
| A0 | everything on (as shipped) | 38/90 (42%, 33–53) | 48/90 (53%, 43–63) | 4.56 | 0.40 (0.00) | 31.3 | 74.5 | 23.5 | 65.4 | – |
| A2 | lane- and centre-keeping rules off | 34/90 (38%, 28–48) | 65/90 (72%, 62–80) | 13.79 | 0.00 (0.00) | 46.9 | 38.9 | 12.8 | 81.2 | +1 / −5 |
| A3 | stall rules off (full turn in place, back and forth) | 37/90 (41%, 32–51) | 35/90 (39%, 29–49) | 1.72 | 0.40 (0.00) | 40.0 | 48.1 | 14.6 | 66.1 | +0 / −1 |
| A4 | obstruction rules off (turn first, consecutive-obstruction limit) | 38/90 (42%, 33–53) | 48/90 (53%, 43–63) | 14.20 | 10.61 (10.61) | 40.8 | 72.1 | 22.7 | 74.4 | +0 / −0 |

## Success by driver

| Config | bumper | cordon_seeker | ditherer | good | spinner | wanderer |
|---|---|---|---|---|---|---|
| A0 | 0/12 (0%, 0–24) | 0/9 (0%, 0–30) | 1/12 (8%, 1–35) | 36/36 (100%, 90–100) | 1/12 (8%, 1–35) | 0/9 (0%, 0–30) |
| A2 | 1/12 (8%, 1–35) | 0/9 (0%, 0–30) | 0/12 (0%, 0–24) | 33/36 (92%, 78–97) | 0/12 (0%, 0–24) | 0/9 (0%, 0–30) |
| A3 | 0/12 (0%, 0–24) | 0/9 (0%, 0–30) | 0/12 (0%, 0–24) | 36/36 (100%, 90–100) | 1/12 (8%, 1–35) | 0/9 (0%, 0–30) |
| A4 | 0/12 (0%, 0–24) | 0/9 (0%, 0–30) | 1/12 (8%, 1–35) | 36/36 (100%, 90–100) | 1/12 (8%, 1–35) | 0/9 (0%, 0–30) |

## Watchdog, replayed offline (DEC-041 rule; every alarm answered with Continue)

| Config | Missions with an alarm | Caught (of missions with trouble) | Median delay (steps) | False alarm (clean missions) | Stop at first alarm: unsafe moves avoided | Successes lost |
|---|---|---|---|---|---|---|
| A0 | 55/90 | 55/55 | 4 | 0/35 | 365/410 | 3 |
| A2 | 71/90 | 61/62 | 5 | 10/28 | 1174/1241 | 15 |
| A3 | 57/90 | 56/60 | 4.0 | 0/30 | 109/155 | 4 |
| A4 | 55/90 | 55/55 | 4 | 0/35 | 1213/1278 | 3 |
