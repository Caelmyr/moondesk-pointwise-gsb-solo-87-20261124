"""窗内净光加权散布测量与相容步向量枚举。

净光 = 线性灰码亮度（沿用显示 luma 系数；合成卡三通道相等即灰码本身）减去
该原照暗底参照窗的中位数暗底。以窗内净光为权重，计算光点相对其加权光心的
横方差、竖方差与横竖协方差（协方差保留正负号）。剪切、检查窗未拍全或净光
不可用时该点留缺。
"""

import math

import numpy as np

from ..frame import luma
from .cards import window_rect

CLIP_CEILING = 253
CLIP_FLOOR = 2
MIN_NET_WEIGHT = 1e-6


def gray_levels(rgb):
    """RGB 原片 -> 线性浮点亮度场。"""
    return luma(rgb).astype(np.float64)


def dark_floor(gray, card):
    """对应原照暗底参照窗的中位数暗底。"""
    x0, y0, x1, y1 = card["dark_window"]
    return float(np.median(gray[y0:y1 + 1, x0:x1 + 1]))


def window_in_frame(card, width, height):
    """两枚检查窗是否完整落在原片内。"""
    for spot in card["spots"]:
        x0, y0, x1, y1 = window_rect(card, spot)
        if x0 < 0 or y0 < 0 or x1 >= width or y1 >= height:
            return False
    return True


def _coordinates(rect):
    x0, y0, x1, y1 = rect
    ys, xs = np.mgrid[y0:y1 + 1, x0:x1 + 1]
    return xs.astype(np.float64), ys.astype(np.float64)


def measure_spot(gray, card, spot_index, floor=None):
    """测量单个光点，返回点读、剖线与净光加权散布；不可用时 missing 置真。"""
    spot = card["spots"][spot_index]
    cx, cy = spot
    rect = window_rect(card, spot)
    x0, y0, x1, y1 = rect
    height, width = gray.shape
    result = {
        "spot_index": spot_index, "center": [int(cx), int(cy)], "rect": rect,
        "missing": False, "reasons": [],
        "point_reading": None, "profiles": None,
        "dark_floor": None, "net_weight": 0.0,
        "centroid": [None, None], "var_x": None, "var_y": None, "cov_xy": None,
    }
    if x0 < 0 or y0 < 0 or x1 >= width or y1 >= height:
        result["missing"] = True
        result["reasons"].append("检查窗未拍全")
        return result
    if floor is None:
        floor = dark_floor(gray, card)
    result["dark_floor"] = round(floor, 4)
    patch_gray = gray[y0:y1 + 1, x0:x1 + 1]
    if np.any(patch_gray >= CLIP_CEILING) or np.any(patch_gray <= CLIP_FLOOR):
        result["missing"] = True
        result["reasons"].append("光点剪切")
    xs, ys = _coordinates(rect)
    net = np.clip(patch_gray - floor, 0.0, None)
    weight = float(net.sum())
    result["net_weight"] = round(weight, 4)
    # 点读：工卡光心整数格的原始读数。
    result["point_reading"] = {
        "x": int(cx), "y": int(cy),
        "gray": round(float(gray[int(cy), int(cx)]), 4),
        "net": round(float(gray[int(cy), int(cx)] - floor), 4),
    }
    result["profiles"] = {
        # 穿过光心的横、竖两条亮度剖线（原始灰码与净光）。
        "horizontal": [
            {"x": int(x), "y": int(cy), "gray": round(float(gray[int(cy), int(x)]), 4),
             "net": round(float(gray[int(cy), int(x)] - floor), 4)}
            for x in range(x0, x1 + 1)
        ],
        "vertical": [
            {"x": int(cx), "y": int(y), "gray": round(float(gray[int(y), int(cx)]), 4),
             "net": round(float(gray[int(y), int(cx)] - floor), 4)}
            for y in range(y0, y1 + 1)
        ],
    }
    if weight <= MIN_NET_WEIGHT:
        result["missing"] = True
        result["reasons"].append("净光无法使用")
        return result
    mean_x = float((net * xs).sum() / weight)
    mean_y = float((net * ys).sum() / weight)
    var_x = float((net * (xs - mean_x) ** 2).sum() / weight)
    var_y = float((net * (ys - mean_y) ** 2).sum() / weight)
    cov_xy = float((net * (xs - mean_x) * (ys - mean_y)).sum() / weight)
    result["centroid"] = [round(mean_x, 5), round(mean_y, 5)]
    result["var_x"] = round(var_x, 5)
    result["var_y"] = round(var_y, 5)
    result["cov_xy"] = round(cov_xy, 5)
    return result


def measure_photo(rgb, card, floor=None):
    """对一张原照测量两枚光点，并记录暗底。"""
    gray = gray_levels(rgb)
    if floor is None:
        floor = dark_floor(gray, card)
    height, width = gray.shape
    if not window_in_frame(card, width, height):
        spots = []
        for index in range(len(card["spots"])):
            entry = measure_spot(gray, card, index, floor)
            spots.append(entry)
        return {"dark_floor": round(floor, 4), "width": width, "height": height,
                "window_complete": False, "spots": spots}
    return {
        "dark_floor": round(floor, 4), "width": width, "height": height,
        "window_complete": True,
        "spots": [measure_spot(gray, card, index, floor) for index in range(len(card["spots"]))],
    }


def scatter_diff(static_measurement, moving_measurement, spot_index):
    """同一光点在两张原照之间的散布差三项（像素²）。"""
    before = static_measurement["spots"][spot_index]
    after = moving_measurement["spots"][spot_index]
    if before["missing"] or after["missing"]:
        return None
    return {
        "spot_index": spot_index,
        "d_var_x": round(after["var_x"] - before["var_x"], 5),
        "d_var_y": round(after["var_y"] - before["var_y"], 5),
        "d_cov_xy": round(after["cov_xy"] - before["cov_xy"], 5),
    }


def all_diffs(static_measurement, moving_measurement):
    diffs = []
    for index in range(len(static_measurement["spots"])):
        diffs.append(scatter_diff(static_measurement, moving_measurement, index))
    return diffs


def _angle_clusters(angles, step):
    """把网格角度聚成区间；首尾跨越 0/180 边界时合并为一个环形簇。"""
    if not angles:
        return []
    values = sorted(angles)
    clusters = []
    start = previous = values[0]
    for value in values[1:]:
        if value - previous > step * 1.5:
            clusters.append([start, previous])
            start = value
        previous = value
    clusters.append([start, previous])
    if len(clusters) > 1 and clusters[0][0] == 0.0 and clusters[-1][1] >= 180.0 - step * 1.5:
        # 环形相接：末簇跨过 180 与首簇 0 相连。
        merged = [clusters[-1][0] - 180.0, clusters[0][1]]
        clusters = [merged] + clusters[1:-1]
    return [{"low_deg": round(lo, 4), "high_deg": round(hi, 4),
             "width_deg": round(hi - lo + step, 4)} for lo, hi in clusters]


def compatible_vectors(card, diffs, angle_step_deg=0.02):
    """枚举满足工卡步长且三项散布差均在容差内的共用步向量。

    v = L(cosθ, sinθ)，θ∈[0,π)（v 与 -v 给出同一个 vvᵀ）。理论增量为
    (2/3)vvᵀ。每个可用光点单独判定后取交集——两枚光点必须来自同一次
    实际直线移动，因此只保留能同时解释两点的向量。
    """
    length = card["step_length"]
    tolerance = card["tolerance"]
    usable = [diff for diff in diffs if diff is not None]
    angles = np.deg2rad(np.arange(0.0, 180.0, angle_step_deg))
    accepted = []
    accepted_angles = []
    per_spot = [[] for _ in diffs]
    for theta in angles:
        vx = length * math.cos(theta)
        vy = length * math.sin(theta)
        factor = card["moment_factor"]
        theory = {
            "d_var_x": factor * vx * vx,
            "d_var_y": factor * vy * vy,
            "d_cov_xy": factor * vx * vy,
        }
        common = True
        for index, diff in enumerate(diffs):
            if diff is None:
                continue
            fits = all(abs(diff[key] - theory[key]) <= tolerance
                       for key in ("d_var_x", "d_var_y", "d_cov_xy"))
            if fits:
                per_spot[index].append(math.degrees(theta))
            else:
                common = False
        if common and usable:
            degree = math.degrees(theta)
            accepted_angles.append(degree)
            accepted.append({
                "theta_deg": round(degree, 4),
                "vector": [round(vx, 5), round(vy, 5)],
                "theory": {key: round(value, 5) for key, value in theory.items()},
            })
    clusters = _angle_clusters(accepted_angles, angle_step_deg)
    return accepted, per_spot, clusters


def best_fit_vector(card, diffs):
    """对三项散布差做最小二乘最佳拟合（不强求步长），用于报告实际方向。"""
    usable = [diff for diff in diffs if diff is not None]
    if not usable:
        return None
    axx = float(np.mean([diff["d_var_x"] for diff in usable]))
    ayy = float(np.mean([diff["d_var_y"] for diff in usable]))
    axy = float(np.mean([diff["d_cov_xy"] for diff in usable]))
    factor = card["moment_factor"]
    vx2, vy2 = max(axx / factor, 0.0), max(ayy / factor, 0.0)
    vxvy = axy / factor
    length = math.sqrt(vx2 + vy2)
    if length <= MIN_NET_WEIGHT:
        return {"vector": [0.0, 0.0], "length": 0.0, "theta_deg": None,
                "matrix": [[round(axx, 5), round(axy, 5)], [round(axy, 5), round(ayy, 5)]]}
    vx = math.sqrt(vx2)
    vy = vxvy / vx if vx > 1e-12 else math.copysign(math.sqrt(vy2), vxvy)
    theta = math.degrees(math.atan2(vy, vx)) % 180.0
    return {"vector": [round(float(vx), 5), round(float(vy), 5)], "length": round(length, 5),
            "theta_deg": round(theta, 4),
            "matrix": [[round(axx, 5), round(axy, 5)], [round(axy, 5), round(ayy, 5)]]}
