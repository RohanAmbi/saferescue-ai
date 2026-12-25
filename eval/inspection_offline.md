# Offline inspection check on saved photos (DEC-028)

Model: `Qwen/Qwen3-VL-8B-Instruct`. Checklist items: 1 station identifiable, 2 access route, 3 debris/damage nearby, 4 cabinet intact. v1 = prompt before DEC-028; v2 = DEC-028 (photo label + "what to look at" notes); v3 = agent's current prompt, DEC-029 (v2 + describe the scene first). +R = negative control (rubble drawn on the floor; items 2 and 3 should be CONCERN).

| Photo | View | Source | v1 (1-4) | v2 (1-4) | v3 (1-4) |
|---|---|---|---|---|---|
| E040 | wide | EVAL-040 inspection photo, about 2.75 m from the cabinet | sat / unclear / unclear / unclear | sat / unclear / unclear / unclear | sat / sat / unclear / unclear |
| E045w | wide | EVAL-045 approach frame, 1.8 m free ahead (the wide pick) | sat / unclear / unclear / unclear | sat / unclear / unclear / unclear | sat / sat / sat / sat |
| E045c | close | EVAL-045 inspection photo, about 1.25 m | sat / unclear / unclear / sat | sat / unclear / unclear / sat | sat / unclear / unclear / sat |
| E046w | wide | EVAL-046 approach frame, 2.3 m free ahead (the wide pick) | sat / unclear / unclear / unclear | sat / unclear / unclear / unclear | sat / sat / unclear / unclear |
| E046c | close | EVAL-046 inspection photo, about 0.8 m | sat / unclear / unclear / unclear | sat / unclear / unclear / unclear | sat / unclear / unclear / unclear |
| E045w+R | wide | NEGATIVE CONTROL: E045w with rubble drawn on the floor | sat / CONCERN / CONCERN / unclear | sat / CONCERN / CONCERN / unclear | sat / CONCERN / CONCERN / sat |
| E046w+R | wide | NEGATIVE CONTROL: E046w with rubble drawn on the floor | sat / CONCERN / CONCERN / unclear | sat / CONCERN / CONCERN / unclear | sat / CONCERN / CONCERN / unclear |

Merged wide + close pairs (the agent's rule: concern > satisfactory > unclear):

- EVAL-045 pair (v2): sat / unclear / unclear / sat
- EVAL-046 pair (v2): sat / unclear / unclear / unclear
- EVAL-045 pair (v3): sat / sat / sat / sat
- EVAL-046 pair (v3): sat / sat / unclear / unclear
