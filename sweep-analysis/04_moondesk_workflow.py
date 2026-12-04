"""Drive the live MoonDesk HTTP API: import datum photos, verify orientation
pegs by point readings, run brightness profiles, and retain inspection reports
("保存检查") recording the adopted orientation, surface envelope and source.

Run: python3 -I 04_moondesk_workflow.py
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

# Work-card disk: center (200,175), radius 142 -> bbox [58,33,342,317]
DISK = [58, 33, 342, 317]
# Projected pixel bboxes (from adoption.json, rounded inward to envelope area)
EAST_INSPECT = [146, 95, 255, 112]
WEST_INSPECT_FRONT = [92, 95, 185, 112]
EAST_INSPECT_FRONT = [216, 95, 309, 112]
# Profile lines: mid-latitude chord across each envelope's projected span
EAST_LINE = [146, 103, 255, 103]
FRONT_WEST_LINE = [92, 103, 185, 103]
FRONT_EAST_LINE = [216, 103, 309, 103]


def http(method, path, data=None, headers=None):
    req = urlrequest.Request(BASE + path, data=data, method=method,
                             headers=headers or {})
    with urlrequest.urlopen(req) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else None


def multipart(path, fields, files):
    boundary = "----moondesk" + uuid.uuid4().hex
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


def upload_panel(filename, title):
    payload = (INPUTS / filename).read_bytes()
    return multipart("/panels", {"title": title}, {"a": (filename, payload)})


def update_settings(panel_id, revision, settings):
    return http("PUT", f"/panels/{panel_id}/settings",
                json.dumps({"revision": revision, "settings": settings}).encode(),
                {"Content-Type": "application/json"})


def save_report(panel_id, revision, settings, mode):
    return http("POST", f"/panels/{panel_id}/reports",
                json.dumps({"revision": revision, "settings": settings, "mode": mode}).encode(),
                {"Content-Type": "application/json"})


def point(panel_id, settings, xy):
    return http("POST", f"/panels/{panel_id}/point",
                json.dumps({"settings": settings, "point": xy}).encode(),
                {"Content-Type": "application/json"})


def base_settings(inspect, line):
    return {"light": "a", "threshold": 75, "arcsec_per_pixel": 1,
            "sun_side": "left", "inspect": inspect, "disk": DISK,
            "bright": [146, 95, 200, 112], "dark": [200, 95, 255, 112],
            "line": line}


def main():
    result = {}

    front = upload_panel("datum-front.png", "M90 定位核向 · datum-front 原照")
    east = upload_panel("datum-east.png", "M90 实扫单采用 · datum-east 原照 East+33")
    result["panels"] = {"front": {"id": front["id"], "title": front["title"],
                                  "revision": front["revision"],
                                  "source_hash": front["sources"]["a"]["hash"],
                                  "source_name": front["sources"]["a"]["name"]},
                        "east": {"id": east["id"], "title": east["title"],
                                 "revision": east["revision"],
                                 "source_hash": east["sources"]["a"]["hash"],
                                 "source_name": east["sources"]["a"]["name"]}}

    # --- datum-front: verify the three orientation pegs land where the card model says ---
    fs = base_settings(WEST_INSPECT_FRONT, FRONT_WEST_LINE)
    front = update_settings(front["id"], front["revision"], fs)
    peg_pixels = {"orange(220,100,40) lonlat(-54,12)": [88, 146],
                  "yellow(220,188,45) lonlat(0,-18)": [200, 219],
                  "cyan(43,178,221) lonlat(54,16)": [311, 136]}
    result["front_peg_point_readings"] = {
        label: point(front["id"], fs, xy) for label, xy in peg_pixels.items()}

    # front photo profile evidence: both envelopes fail the guard (profile line inside)
    saved = save_report(front["id"], front["revision"], fs, "profile")
    result["front_west_profile_report"] = {"report_id": saved["report"]["id"],
                                           "heading": saved["report"]["heading"],
                                           "rows": len(saved["report"]["rows"]),
                                           "settings": saved["report"]["settings"]}
    front = saved["panel"]

    fs2 = base_settings(EAST_INSPECT_FRONT, FRONT_EAST_LINE)
    front = update_settings(front["id"], front["revision"], fs2)
    saved = save_report(front["id"], front["revision"], fs2, "profile")
    result["front_east_profile_report"] = {"report_id": saved["report"]["id"],
                                           "rows": len(saved["report"]["rows"]),
                                           "settings": saved["report"]["settings"]}
    front = saved["panel"]

    # --- datum-east: adopted orientation for East+33 ---
    es = base_settings(EAST_INSPECT, EAST_LINE)
    east = update_settings(east["id"], east["revision"], es)
    # point readings on the three orientation pegs within the adopted source photo
    east_peg_pixels = {"orange(-54,12)": [61, 146], "yellow(0,-18)": [127, 219],
                       "cyan(54,16)": [249, 136]}
    result["east_peg_point_readings"] = {
        label: point(east["id"], es, xy) for label, xy in east_peg_pixels.items()}
    # disk-edge sanity: projected envelope corners must read in_disk=True
    corner_pixels = [[146, 111], [253, 111], [250, 96], [150, 96]]
    result["east_envelope_corner_readings"] = [point(east["id"], es, xy) for xy in corner_pixels]

    saved = save_report(east["id"], east["revision"], es, "profile")
    report = saved["report"]
    result["adopted_east_profile_report"] = {
        "panel_id": east["id"], "report_id": report["id"], "mode": report["mode"],
        "heading": report["heading"], "source": report["sources"]["a"],
        "settings": report["settings"], "row_count": len(report["rows"]),
        "first_rows": report["rows"][:3], "last_rows": report["rows"][-3:],
        "all_rows_in_disk": all(r["in_disk"] for r in report["rows"]),
        "luma_min": min(r["luma"] for r in report["rows"]),
        "luma_max": max(r["luma"] for r in report["rows"])}
    result["final_panel_revision"] = saved["panel"]["revision"]

    (ART / "moondesk_workflow.json").write_text(json.dumps(result, indent=2, ensure_ascii=False))
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
