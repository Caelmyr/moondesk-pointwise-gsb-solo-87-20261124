"""Annotate each return photo with the true short great-circle sweep arc and
the 1-degree exclusion cap border, projected using the photo's OWN fitted
camera meridian. Also mark the straight pixel chord for contrast, proving a
straight line in the image cannot clear a cap on the sphere.

Run: python3 -I 05_annotate_returns.py <inputs-dir> <out-dir>
"""
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, "/opt/pointwise-env/site-packages")
import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from importlib import import_module

g = import_module("02_sphere_geometry")
pegs_mod = import_module("01_pegs_and_orientation")
find_pegs = pegs_mod.find_pegs
ROUTE = pegs_mod.ROUTE
CX, CY, R = 200.0, 175.0, 142.0


def project_vec(vec, cam):
    X, Y, Z = vec
    c, s = math.cos(math.radians(cam)), math.sin(math.radians(cam))
    u = -s * X + c * Y
    w = c * X + s * Y
    x = CX + R * u
    y = CY - R * Z
    visible = w > 0
    return x, y, visible


def slerp(p0, p1, t):
    dot = max(-1.0, min(1.0, float(np.dot(p0, p1))))
    theta = math.acos(dot)
    if theta < 1e-12:
        return p0
    return (math.sin((1 - t) * theta) * p0 + math.sin(t * theta) * p1) / math.sin(theta)


def main():
    inputs, outdir = Path(sys.argv[1]), Path(sys.argv[2])
    outdir.mkdir(parents=True, exist_ok=True)
    geom = json.loads(Path(__file__).with_name("geometry.json").read_text())
    summary = {}
    for path in sorted(inputs.glob("*-return-*.png")):
        rgb = np.array(Image.open(path).convert("RGB"))
        cam = geom["fitted_meridians"][path.name]["cam_deg"]
        img = Image.fromarray(rgb).convert("RGB")
        draw = ImageDraw.Draw(img)
        route = {}
        for label, color in ROUTE.items():
            found = find_pegs(rgb, color)
            if found:
                px, py, _ = max(found, key=lambda c: c[2])
                lon, lat, vec = g.unproject(px, py, cam)
                route[label] = (px, py, np.array(vec))
        note = ""
        if "start_pink" in route and "end_green" in route and "cap_purple" in route:
            p0, p1, pc = route["start_pink"][2], route["end_green"][2], route["cap_purple"][2]
            # straight image chord (dashed look: thin grey)
            draw.line([route["start_pink"][:2], route["end_green"][:2]], fill=(170, 170, 170), width=1)
            # true short great-circle arc, densely sampled on the sphere
            arc_pts = []
            for t in np.linspace(0, 1, 400):
                q = slerp(p0, p1, float(t))
                x, y, vis = project_vec(q, cam)
                if vis:
                    arc_pts.append((x, y))
            draw.line(arc_pts, fill=(255, 255, 0), width=2)
            # cap border: small circle radius 1 deg about cap peg
            cap_lon = math.atan2(pc[1], pc[0])
            cap_lat = math.asin(pc[2])
            north = np.array([-math.sin(cap_lon), math.cos(cap_lon), 0.0])
            east = np.cross(north, pc)
            border = []
            for a in np.linspace(0, 2 * math.pi, 120):
                q = (math.cos(math.radians(1)) * pc
                     + math.radians(1) * 0 + math.sin(math.radians(1))
                     * (math.cos(a) * north + math.sin(a) * east))
                q = q / np.linalg.norm(q)
                x, y, vis = project_vec(q, cam)
                if vis:
                    border.append((x, y))
            if len(border) > 2:
                draw.polygon(border, outline=(149, 96, 255))
            analytic, dense, where, arc_len = g.arc_min_distance(p0, p1, pc)
            # mark the closest surface point on the arc
            nrm = np.cross(p0, p1)
            nrm = nrm / np.linalg.norm(nrm)
            q = pc - np.dot(pc, nrm) * nrm
            q = q / np.linalg.norm(q)
            if not (g.ang_deg(q, p0) <= arc_len + 1e-9 and g.ang_deg(q, p1) <= arc_len + 1e-9):
                q = p0 if g.ang_deg(pc, p0) <= g.ang_deg(pc, p1) else p1
            cxp, cyp, _ = project_vec(q, cam)
            draw.ellipse((cxp - 4, cyp - 4, cxp + 4, cyp + 4), outline=(255, 255, 255), width=2)
            clon = math.degrees(math.atan2(q[1], q[0]))
            clat = math.degrees(math.asin(q[2]))
            note = (f"min d={analytic:.3f} deg (border 1.000), arc={arc_len:.2f} deg, "
                    f"closest=({clon:.2f},{clat:.2f}) {where}")
            draw.text((8, 8), note, fill=(255, 255, 255))
            summary[path.name] = {"cam_deg": cam, "min_distance_deg": round(analytic, 4),
                                  "closest_point_lonlat": [round(clon, 4), round(clat, 4)],
                                  "clearance_deg": round(analytic - 1.0, 4),
                                  "touches_cap": analytic <= 1.0 + 1e-9,
                                  "arc_length_deg": round(arc_len, 3)}
        else:
            missing = [k for k in ("start_pink", "end_green", "cap_purple") if k not in route]
            note = "EVIDENCE GAP - missing peg: " + ",".join(missing)
            draw.text((8, 8), note, fill=(255, 90, 90))
            summary[path.name] = {"cam_deg": cam, "evidence_gap": missing}
        out = outdir / path.name.replace(".png", "-annotated.png")
        img.save(out)
        print(path.name, "->", out.name, "|", note)
    (Path(__file__).with_name("annotations_summary.json")).write_text(
        json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
