"""Adopt one actual camera orientation; quantify margins with FITTED meridians
and project the envelope corners to source pixels for MoonDesk rectangles.

Run: python3 -I 03_adoption.py <inputs-dir>
"""
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, "/opt/pointwise-env/site-packages")
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from importlib import import_module

g = import_module("02_sphere_geometry")
pegs_mod = import_module("01_pegs_and_orientation")

CX, CY, R = 200.0, 175.0, 142.0
GUARD = 0.65
ENVELOPES = g.ENVELOPES


def project(lon, lat, cam):
    cl = math.cos(math.radians(lat))
    x = CX + R * cl * math.sin(math.radians(lon - cam))
    y = CY - R * math.sin(math.radians(lat))
    visible = cl * math.cos(math.radians(lon - cam)) > 0
    return x, y, visible


def envelope_pixels(env, cam):
    lat0, lat1 = env["lat"]
    lon0, lon1 = env["lon"]
    corners = [(lon0, lat0), (lon1, lat0), (lon1, lat1), (lon0, lat1)]
    pts = [project(lo, la, cam) for lo, la in corners]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return {"corner_pixels": [[round(x, 2), round(y, 2), vis] for x, y, vis in pts],
            "bbox_int": [int(math.floor(min(xs))), int(math.floor(min(ys))),
                         int(math.ceil(max(xs))) + 1, int(math.ceil(max(ys))) + 1],
            "all_visible": all(p[2] for p in pts)}


def main():
    inputs = Path(sys.argv[1])
    geom = json.loads(Path(__file__).with_name("geometry.json").read_text())
    fitted = {k: v["cam_deg"] for k, v in geom["fitted_meridians"].items()}

    out = {"actual_camera_meridians": fitted, "adoption_checks": {},
           "projected_envelope_pixels": {}}

    cases = {
        "datum-front.png": ("West-33", "East+33"),
        "datum-west.png": ("West-33", "East+33"),
        "datum-east.png": ("West-33", "East+33"),
    }
    for photo, envs in cases.items():
        cam = fitted[photo]
        out["adoption_checks"][photo] = {"cam_deg": cam, "rig_range_ok": -48 <= cam <= 48,
                                          "envelopes": {}}
        for name in envs:
            gmin, corners = g.envelope_min_mu(ENVELOPES[name], cam)
            out["adoption_checks"][photo]["envelopes"][name] = {
                "min_mu_over_closed_envelope": round(gmin, 6),
                "guard": GUARD, "margin": round(gmin - GUARD, 6),
                "passes": bool(gmin >= GUARD), "corner_mu": corners}

    # projected source-pixel rectangles for the adopted east datum
    for photo in ("datum-east.png", "datum-west.png", "datum-front.png"):
        cam = fitted[photo]
        out["projected_envelope_pixels"][photo] = {
            name: envelope_pixels(env, cam) for name, env in ENVELOPES.items()}

    # visible fraction evidence for the rejected envelope under each oblique cam
    for photo in ("datum-east.png", "datum-west.png"):
        cam = fitted[photo]
        lons = np.linspace(-58, 58, 20001)
        lats = np.linspace(27, 34, 3001)
        mu_grid = (np.cos(np.radians(lats))[:, None]
                   * np.cos(np.radians(lons - cam))[None, :])
        total = mu_grid.size
        visible = int((mu_grid > 0).sum())
        guard_ok = int((mu_grid >= GUARD).sum())
        out.setdefault("combined_band_evidence", {})[photo] = {
            "cam_deg": round(cam, 4),
            "lon_band_minus58_to_58_lat27_to_34": {
                "visible_fraction": round(visible / total, 6),
                "fraction_meeting_guard": round(guard_ok / total, 6),
                "west_envelope_guard_fraction": None,
                "east_envelope_guard_fraction": None},
        }
        for name, env in ENVELOPES.items():
            lo2 = np.linspace(*env["lon"], 10001)
            la2 = np.linspace(*env["lat"], 3001)
            mg = (np.cos(np.radians(la2))[:, None]
                  * np.cos(np.radians(lo2 - cam))[None, :])
            out["combined_band_evidence"][photo][name] = {
                "visible_fraction": round(float((mg > 0).mean()), 6),
                "fraction_meeting_guard": round(float((mg >= GUARD).mean()), 6),
                "min_mu": round(float(mg.min()), 6)}

    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
