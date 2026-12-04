"""Import the five independent return photos into MoonDesk as separate panels
and retain point-reading + profile evidence for their actual route pegs.
The adopted datum-east adoption record is never modified.

Run: python3 -I 06_returns_into_moondesk.py
"""
import json
import sys
import uuid
from pathlib import Path
from urllib import request as urlrequest

sys.path.insert(0, "/opt/pointwise-env/site-packages")

BASE = "http://127.0.0.1:19890/moon"
INPUTS = Path("/workspace/data/sphere-sweep-inputs")
ART = Path("/workspace/sweep-analysis")
DISK = [58, 33, 342, 317]
ROUTE_PIXELS = {
    "start_pink": [148, 105], "end_green": [252, 105], "cap_purple": [200, 97],
}


def http(method, path, data=None, headers=None):
    req = urlrequest.Request(BASE + path, data=data, method=method, headers=headers or {})
    with urlrequest.urlopen(req) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else None


def multipart(path, fields, files):
    boundary = "----moonret" + uuid.uuid4().hex
    body = bytearray()
    for name, value in fields.items():
        body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode()
    for name, (filename, payload) in files.items():
        body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; "
                 f"filename=\"{filename}\"\r\nContent-Type: image/png\r\n\r\n").encode()
        body += payload + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    return http("POST", path, bytes(body),
                {"Content-Type": f"multipart/form-data; boundary={boundary}"})


def point(panel_id, settings, xy):
    return http("POST", f"/panels/{panel_id}/point",
                json.dumps({"settings": settings, "point": xy}).encode(),
                {"Content-Type": "application/json"})


def main():
    geom = json.loads((ART / "geometry.json").read_text())
    files = ["west-return-clear.png", "west-return-cap-crossing.png",
             "west-return-missing-end.png", "east-return-clear.png",
             "east-return-cap-crossing.png"]
    out = {}
    for name in files:
        payload = (INPUTS / name).read_bytes()
        panel = multipart("/panels", {"title": f"M90 独立回照 · {name}"},
                          {"a": (name, payload)})
        settings = {"light": "a", "threshold": 75, "arcsec_per_pixel": 1,
                    "sun_side": "left", "inspect": [120, 80, 280, 130],
                    "disk": DISK, "bright": [140, 95, 200, 120],
                    "dark": [200, 95, 260, 120], "line": [140, 105, 260, 105]}
        panel = http("PUT", f"/panels/{panel['id']}/settings",
                     json.dumps({"revision": panel["revision"], "settings": settings}).encode(),
                     {"Content-Type": "application/json"})
        readings = {label: point(panel["id"], settings, xy)
                    for label, xy in ROUTE_PIXELS.items()}
        saved = http("POST", f"/panels/{panel['id']}/reports",
                     json.dumps({"revision": panel["revision"], "settings": settings,
                                 "mode": "profile"}).encode(),
                     {"Content-Type": "application/json"})
        out[name] = {
            "panel_id": panel["id"], "report_id": saved["report"]["id"],
            "source_hash": panel["sources"]["a"]["hash"],
            "fitted_cam_deg": geom["fitted_meridians"][name]["cam_deg"],
            "point_rgb": {k: v["rgb"] for k, v in readings.items()},
            "route_check": geom["route_checks"][name],
        }
        print("retained", name, out[name]["panel_id"], out[name]["report_id"])
    (ART / "returns_moondesk.json").write_text(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
