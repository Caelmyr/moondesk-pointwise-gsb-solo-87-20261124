"""Sphere geometry for the M90 sweep work card.

1. Fit each photo's actual camera meridian by least squares on the three
   known orientation pegs (work-card projected_native_point model).
2. Evaluate the directional sampling guard over the FULL closed envelope,
   borders included: mu = cos(lat)*cos(lon-cam); native/normal area ratio
   is mu; guard requires mu >= 0.65 everywhere.
3. Unproject route pegs (start/end/cap) from pixels to sphere lon/lat using
   the photo's actual fitted meridian, then measure the minimum great-circle
   angular distance from the exclusion cap (1 deg radius about the cap peg)
   along the SHORT great-circle arc joining the two endpoint pegs.

Run: python3 -I 02_sphere_geometry.py <inputs-dir>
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

pegs_mod = import_module("01_pegs_and_orientation")
find_pegs = pegs_mod.find_pegs
ORIENTATION = pegs_mod.ORIENTATION
ROUTE = pegs_mod.ROUTE

CX, CY, R = 200.0, 175.0, 142.0
GUARD = 0.65
CAP_RADIUS_DEG = 1.0

ENVELOPES = {
    "West-33": {"lat": (27, 34), "lon": (-58, -8)},
    "East+33": {"lat": (27, 34), "lon": (8, 58)},
}
RIG_RANGE = (-48.0, 48.0)


def fit_camera(rgb):
    """Least squares of camera meridian using exact projection model."""
    obs = []
    for spec in ORIENTATION.values():
        found = find_pegs(rgb, spec["rgb"])
        if not found:
            continue
        px, py, _ = max(found, key=lambda c: c[2])
        lon, lat = spec["lonlat"]
        u = (px - CX) / R
        cl = math.cos(math.radians(lat))
        # u = cl * sin(lon - cam)  => cam = lon - asin(u/cl)
        ratio = max(-1.0, min(1.0, u / cl))
        cam = lon - math.degrees(math.asin(ratio))
        obs.append((spec["lonlat"], px, py, cam))
    cams = [o[3] for o in obs]
    return float(np.mean(cams)), float(np.std(cams)), obs


def mu(lon_deg, lat_deg, cam_deg):
    """Native projected area / normal area = incidence cosine."""
    return math.cos(math.radians(lat_deg)) * math.cos(math.radians(lon_deg - cam_deg))


def envelope_min_mu(env, cam):
    """mu is separable and monotonic; minimum over closed rectangle is at a
    corner. Evaluate a dense grid as well for evidence."""
    lat0, lat1 = env["lat"]
    lon0, lon1 = env["lon"]
    lats = np.linspace(lat0, lat1, 1401)
    lons = np.linspace(lon0, lon1, 10001)
    vals = (np.cos(np.radians(lats))[:, None]
            * np.cos(np.radians(lons - cam))[None, :])
    grid_min = float(vals.min())
    corners = [(lo, la) for lo in (lon0, lon1) for la in (lat0, lat1)]
    corner_mu = {f"lon{lo},lat{la}": round(mu(lo, la, cam), 6) for lo, la in corners}
    return grid_min, corner_mu


def feasible_cam_range(env):
    """All meridians c in RIG_RANGE with mu>=0.65 over the whole envelope.
    Requirement at worst latitude: |lon-c| <= max_d for every lon in [lon0,lon1],
    i.e. c >= lon1-max_d AND c <= lon0+max_d (closed interval), then intersect
    the rig's continuous adjustment range.
    """
    lat0, lat1 = env["lat"]
    lon0, lon1 = env["lon"]
    # worst latitude = largest abs latitude -> cos smallest (both positive range)
    lat_worst = max(abs(lat0), abs(lat1))
    max_d = math.degrees(math.acos(GUARD / math.cos(math.radians(lat_worst))))
    lo = max(RIG_RANGE[0], lon1 - max_d)
    hi = min(RIG_RANGE[1], lon0 + max_d)
    return lo, hi, max_d


def unit(lon_deg, lat_deg):
    lo, la = math.radians(lon_deg), math.radians(lat_deg)
    return np.array([math.cos(la) * math.cos(lo),
                     math.cos(la) * math.sin(lo),
                     math.sin(la)])


def unproject(px, py, cam):
    """Pixel -> sphere lon/lat for near-side point under fitted meridian."""
    u = (px - CX) / R
    v = (CY - py) / R
    w = math.sqrt(max(0.0, 1.0 - u * u - v * v))
    # view frame: x_view=(-sin cam, cos cam, 0) east in image,
    # y_view=(0,0,1) north pole, z_view=(cos cam, sin cam, 0) toward camera.
    c, s = math.cos(math.radians(cam)), math.sin(math.radians(cam))
    X = c * w - s * u
    Y = s * w + c * u
    Z = v
    lon = math.degrees(math.atan2(Y, X))
    lat = math.degrees(math.asin(max(-1, min(1, Z))))
    return lon, lat, (X, Y, Z)


def ang_deg(a, b):
    return math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(a, b))))))


def arc_min_distance(p_start, p_end, p_cap):
    """Min great-circle angular distance (deg) from cap to the short arc."""
    n = np.cross(p_start, p_end)
    n = n / np.linalg.norm(n)
    # Closest point on full great circle to cap:
    q = p_cap - np.dot(p_cap, n) * n
    q = q / np.linalg.norm(q)
    arc_len = ang_deg(p_start, p_end)
    d_start = ang_deg(q, p_start)
    d_end = ang_deg(q, p_end)
    if d_start <= arc_len + 1e-9 and d_end <= arc_len + 1e-9:
        closest = q
        where = "interior"
    else:
        ds, de = ang_deg(p_cap, p_start), ang_deg(p_cap, p_end)
        closest = p_start if ds <= de else p_end
        where = "endpoint"
    # dense sampling as independent cross-check (SLERP along short arc)
    ts = np.linspace(0.0, 1.0, 200001)
    theta = math.radians(arc_len)
    pts = (np.sin((1 - ts) * theta)[:, None] * p_start
           + np.sin(ts * theta)[:, None] * p_end) / math.sin(theta)
    pts /= np.linalg.norm(pts, axis=1, keepdims=True)
    dots = np.clip(pts @ p_cap, -1.0, 1.0)
    dense_min = float(np.degrees(np.arccos(dots)).min())
    analytic = ang_deg(p_cap, closest)
    return analytic, dense_min, where, arc_len


def main():
    inputs = Path(sys.argv[1])
    out = {"fitted_meridians": {}, "envelopes": {}, "route_checks": {}}

    # 1. fitted meridians for every photo
    for path in sorted(inputs.glob("*.png")):
        rgb = np.array(Image.open(path).convert("RGB"))
        cam, std, obs = fit_camera(rgb)
        out["fitted_meridians"][path.name] = {
            "cam_deg": round(cam, 4), "fit_std_deg": round(std, 4),
            "per_peg": [{"peg": list(o[0]), "px": [o[1], o[2]],
                         "cam_from_peg": round(o[3], 4)} for o in obs],
        }

    # 2. sampling guard per envelope under each datum meridian
    for name, env in ENVELOPES.items():
        lo, hi, max_d = feasible_cam_range(env)
        out["envelopes"][name] = {"feasible_cam_range_deg": [round(lo, 3), round(hi, 3)],
                                  "max_abs_lon_offset_deg": round(max_d, 3),
                                  "evaluations": {}}
        for label, cam in (("front", 0.0), ("west_datum", -33.0), ("east_datum", 33.0)):
            gmin, corners = envelope_min_mu(env, cam)
            out["envelopes"][name]["evaluations"][label] = {
                "cam_deg": cam, "min_mu_grid": round(gmin, 6),
                "margin_above_0.65": round(gmin - GUARD, 6),
                "passes_guard": bool(gmin + 1e-12 >= GUARD), "corners": corners,
                "inside_rig_range": bool(RIG_RANGE[0] <= cam <= RIG_RANGE[1]),
            }

    # 3. route peg checks for every return photo (using its OWN fitted cam)
    for path in sorted(inputs.glob("*-return-*.png")):
        rgb = np.array(Image.open(path).convert("RGB"))
        cam = out["fitted_meridians"][path.name]["cam_deg"]
        route = {}
        for label, color in ROUTE.items():
            found = find_pegs(rgb, color)
            if not found:
                route[label] = None
                continue
            px, py, n = max(found, key=lambda c: c[2])
            lon, lat, vec = unproject(px, py, cam)
            route[label] = {"px": [round(px, 2), round(py, 2)], "pixels": n,
                            "lonlat": [round(lon, 4), round(lat, 4)]}
        rec = {"cam_deg": cam, "pegs": route}
        if route["start_pink"] and route["end_green"] and route["cap_purple"]:
            p0 = unit(*route["start_pink"]["lonlat"])
            p1 = unit(*route["end_green"]["lonlat"])
            pc = unit(*route["cap_purple"]["lonlat"])
            analytic, dense, where, arc_len = arc_min_distance(p0, p1, pc)
            rec["arc"] = {
                "short_arc_length_deg": round(arc_len, 4),
                "min_angular_distance_to_cap_deg_analytic": round(analytic, 4),
                "min_angular_distance_dense_sample": round(dense, 4),
                "closest_location": where,
                "cap_border_radius_deg": CAP_RADIUS_DEG,
                "clearance_to_border_deg": round(analytic - CAP_RADIUS_DEG, 4),
                "touches_or_enters_cap": bool(analytic <= CAP_RADIUS_DEG + 1e-9),
            }
            # where does each peg sit relative to both envelopes
            for env_name, env in ENVELOPES.items():
                rec.setdefault("peg_envelope_membership", {})[env_name] = {
                    k: (env["lon"][0] <= v["lonlat"][0] <= env["lon"][1]
                        and env["lat"][0] <= v["lonlat"][1] <= env["lat"][1])
                    for k, v in route.items() if v}
        else:
            rec["arc"] = None
            rec["evidence_gap"] = "missing required endpoint peg"
        out["route_checks"][path.name] = rec

    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
