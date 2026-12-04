"""Locate colored pegs in rendered samples and recover the actual camera meridian.

Input PNGs are disclosed program-rendered samples and passed by absolute path.
Geometry follows work-card.json:
  x = 200 + 142 cos(lat) sin(lon - cam)
  y = 175 - 142 sin(lat)
visible when cos(lat) cos(lon - cam) > 0.
Run with: python3 -I 01_pegs_and_orientation.py <inputs-dir>
"""
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, "/opt/pointwise-env/site-packages")
import numpy as np
from PIL import Image

CX, CY, R = 200.0, 175.0, 142.0

ORIENTATION = {
    "orange": {"rgb": (220, 100, 40), "lonlat": (-54, 12)},
    "yellow": {"rgb": (220, 188, 45), "lonlat": (0, -18)},
    "cyan":   {"rgb": (43, 178, 221), "lonlat": (54, 16)},
}
ROUTE = {
    "start_pink": (250, 66, 140),
    "end_green": (67, 251, 126),
    "cap_purple": (149, 96, 255),
}
TOL = 70.0


def clusters(mask, min_size=3):
    """Return connected 4-neighbor cluster centroids without scipy dependency."""
    h, w = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    out = []
    for yy, xx in zip(*np.nonzero(mask)):
        if seen[yy, xx]:
            continue
        stack = [(yy, xx)]
        seen[yy, xx] = True
        pts = []
        while stack:
            y, x = stack.pop()
            pts.append((y, x))
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ny, nx = y + dy, x + dx
                if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    stack.append((ny, nx))
        if len(pts) >= min_size:
            arr = np.array(pts, dtype=float)
            out.append((float(arr[:, 1].mean()), float(arr[:, 0].mean()), len(pts)))
    return out


def find_pegs(rgb, target):
    dist = np.sqrt(((rgb.astype(float) - np.array(target)) ** 2).sum(axis=2))
    return clusters(dist <= TOL)


def disk_geometry(rgb):
    gray = rgb.mean(axis=2)
    disk = gray > 25
    ys, xs = np.nonzero(disk)
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    return (x0 + x1) / 2.0, (y0 + y1) / 2.0, (x1 - x0) / 2.0, (y1 - y0) / 2.0, disk


def cam_from_orientation(px, py, lon, lat):
    """Two independent estimates of camera meridian from one known peg."""
    u = (px - CX) / R
    v = (CY - py) / R
    cl, sl = math.cos(math.radians(lat)), math.sin(math.radians(lat))
    sin_d = u / cl
    sin_d = max(-1.0, min(1.0, sin_d))
    d1 = math.degrees(math.asin(sin_d))
    lat_est = math.degrees(math.asin(max(-1.0, min(1.0, v))))
    w = math.sqrt(max(0.0, 1.0 - u * u - v * v))
    # cos(delta) = w / cos(lat), choose near side => delta in (-90, 90)
    cos_d = w / cl
    cos_d = max(-1.0, min(1.0, cos_d))
    d2 = math.degrees(math.acos(cos_d))
    # sign from sin
    d2 = d2 if sin_d >= 0 else -d2
    cams = [lon - d1, lon - d2]
    return cams, lat_est, w


def main():
    inputs = Path(sys.argv[1])
    files = sorted(inputs.glob("*.png"))
    summary = {}
    for path in files:
        rgb = np.array(Image.open(path).convert("RGB"))
        dx, dy, rx, ry, disk = disk_geometry(rgb)
        entry = {"disk_fit": {"cx": dx, "cy": dy, "rx": rx, "ry": ry},
                 "orientation": {}, "route": {}}
        cams = []
        for name, spec in ORIENTATION.items():
            found = find_pegs(rgb, spec["rgb"])
            if not found:
                entry["orientation"][name] = None
                continue
            px, py, n = max(found, key=lambda c: c[2])
            lon, lat = spec["lonlat"]
            (c1, c2), lat_est, w = cam_from_orientation(px, py, lon, lat)
            entry["orientation"][name] = {
                "px": [round(px, 2), round(py, 2)], "pixels": n,
                "cam_estimates": [round(c1, 3), round(c2, 3)],
                "lat_back_calc": round(lat_est, 3), "depth_w": round(w, 4),
            }
            cams.extend([c1, c2])
        if cams:
            entry["camera_meridian_deg"] = round(float(np.mean(cams)), 3)
            entry["cam_spread_deg"] = round(max(cams) - min(cams), 3)
        for name, color in ROUTE.items():
            found = find_pegs(rgb, color)
            if not found:
                entry["route"][name] = None
            else:
                px, py, n = max(found, key=lambda c: c[2])
                entry["route"][name] = {"px": [round(px, 2), round(py, 2)], "pixels": n}
        summary[path.name] = entry
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
