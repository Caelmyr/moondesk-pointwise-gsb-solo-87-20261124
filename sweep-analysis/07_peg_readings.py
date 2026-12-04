"""Point readings at the actual detected peg centroids for every return panel."""
import json
import sys
from pathlib import Path
from urllib import request as urlrequest

sys.path.insert(0, "/opt/pointwise-env/site-packages")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from importlib import import_module

pegs_mod = import_module("01_pegs_and_orientation")
BASE = "http://127.0.0.1:19890/moon"
ART = Path("/workspace/sweep-analysis")
DISK = [58, 33, 342, 317]


def http(method, path, data=None, headers=None):
    req = urlrequest.Request(BASE + path, data=data, method=method, headers=headers or {})
    with urlrequest.urlopen(req) as resp:
        return json.loads(resp.read())


def main():
    panels = json.loads((ART / "returns_moondesk.json").read_text())
    orientation = json.loads((ART / "orientation.json").read_text())
    result = {}
    settings = {"light": "a", "threshold": 75, "arcsec_per_pixel": 1,
                "sun_side": "left", "inspect": [120, 80, 280, 130], "disk": DISK,
                "bright": [140, 95, 200, 120], "dark": [200, 95, 260, 120],
                "line": [140, 105, 260, 105]}
    for name, meta in panels.items():
        route = orientation[name]["route"]
        readings = {}
        for label, hit in route.items():
            if hit is None:
                readings[label] = None
                continue
            x, y = int(round(hit["px"][0])), int(round(hit["px"][1]))
            readings[label] = http("POST", f"/panels/{meta['panel_id']}/point",
                                   json.dumps({"settings": settings, "point": [x, y]}).encode(),
                                   {"Content-Type": "application/json"})
        result[name] = {k: (None if v is None else {"px": [v["x"], v["y"]], "rgb": v["rgb"]})
                        for k, v in readings.items()}
    (ART / "returns_peg_readings.json").write_text(json.dumps(result, indent=2, ensure_ascii=False))
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
