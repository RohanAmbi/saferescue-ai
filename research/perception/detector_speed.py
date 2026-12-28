"""Phase 6: detector speed on the laptop CPU (EVAL-077). (1) our trained models, full pipeline, one live frame at a time;
(2) network only for YOLO11n (trained), YOLO11s and YOLO11m (built from the package's configs, one class, random
weights: the speed does not depend on the weights).
Usage: YOLO_OFFLINE=1 python -P -E research/perception/detector_speed.py data/perception <out.json>"""
import json, statistics, sys, time
from pathlib import Path

import torch
from ultralytics import YOLO
from ultralytics.nn.tasks import DetectionModel
from ultralytics.utils.torch_utils import get_flops, select_device

ROOT, OUT = Path(sys.argv[1]), Path(sys.argv[2])
frames = sorted((ROOT / "yolo" / "images" / "live").glob("*.jpg"))[::20][:40]
select_device("cpu", verbose=False)  # sets the CPU threads as ultralytics prediction does
threads = torch.get_num_threads()


def stats(ts):
    ts = sorted(t * 1000 for t in ts)
    return {"median_ms": round(statistics.median(ts), 1), "p90_ms": round(ts[int(0.9 * (len(ts) - 1))], 1), "runs": len(ts)}


out = {"cpu_threads": threads, "frames": len(frames), "pipeline": {}, "network_only": {}}
for name in ("fine_tuned", "from_scratch"):
    model = YOLO(str(ROOT / "colab_results" / "runs" / name / "weights" / "best.pt"))
    for f in frames[:5]:
        model.predict(str(f), imgsz=640, conf=0.5, device="cpu", verbose=False)
    ts = []
    for f in frames:
        t = time.perf_counter()
        model.predict(str(f), imgsz=640, conf=0.5, device="cpu", verbose=False)
        ts.append(time.perf_counter() - t)
    out["pipeline"][name] = stats(ts)
    print("pipeline", name, out["pipeline"][name], flush=True)

x = torch.zeros(1, 3, 480, 640)  # a 640 x 480 frame keeps its shape (480 is a multiple of 32)
nets = {"YOLO11n (ours, fine-tuned)": YOLO(str(ROOT / "colab_results/runs/fine_tuned/weights/best.pt")).model,
        "YOLO11s (untrained)": DetectionModel("yolo11s.yaml", nc=1, verbose=False),
        "YOLO11m (untrained)": DetectionModel("yolo11m.yaml", nc=1, verbose=False)}
for name, net in nets.items():
    net = net.float().fuse(verbose=False).eval() if hasattr(net, "fuse") else net.float().eval()
    params = sum(p.numel() for p in net.parameters())
    gflops = get_flops(net, imgsz=640)
    with torch.inference_mode():
        for _ in range(5):
            net(x)
        ts = []
        for _ in range(30):
            t = time.perf_counter()
            net(x)
            ts.append(time.perf_counter() - t)
    out["network_only"][name] = {"params_million": round(params / 1e6, 2), "gflops_640": round(gflops, 1), **stats(ts)}
    print("network", name, out["network_only"][name], flush=True)
OUT.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
print("written", OUT, flush=True)
