"""工卡：三闪移动单的固定几何与判据。

教学卡为 80×80，同格坐标从 0 起算。两枚校验小光点位于 (26,37) 与 (58,37)，
各自以光点为中心取左右上下 6 像素（含边界）的检查窗。暗底参照窗是
x∈[8,11]、y∈[30,34] 的原格。工卡步长 5 像素；验照时散布差三项各自容许
偏离理论值 0.1 像素²；横纹、竖纹对应的新增方差上限均为 7 像素²（含边界）。
"""

import math

#: 工卡默认值，即题面给定的 80×80 教学卡。
JOB_CARD = {
    "name": "教学卡 80×80 · 三闪移动单",
    "width": 80,
    "height": 80,
    # (x, y) 同格坐标，从 0 起算。
    "spots": [(26, 37), (58, 37)],
    # 以光心为中心，左右/上下各取多少像素，含边界 => 窗边长 2*half+1。
    "window_half": 6,
    # 暗底参照窗（含边界）：x 8..11，y 30..34。
    "dark_window": [8, 30, 11, 34],
    # 一步的实际像素长度（工卡给定，验照时仍须符合）。
    "step_length": 5.0,
    # 验照散布差三项相对理论值的容许偏离（像素²，含边界）。
    "tolerance": 0.1,
    # 横纹需保竖向清晰 => 竖方向新增方差上限；竖纹需保横向清晰 => 横方向上限。
    "variance_limit": 7.0,
    # 三次闪光的站位权重（等亮）：中位之前一站、中位、之后一站。
    "flash_offsets": [-1.0, 0.0, 1.0],
    # 三次等亮站位相对质心的二阶矩系数：E[tt]=2/3。
    "moment_factor": 2.0 / 3.0,
}


def load_card(overrides=None):
    """返回一份工卡副本，允许用覆盖值做参数化练习。"""
    card = {key: _copy(value) for key, value in JOB_CARD.items()}
    if overrides:
        for key, value in overrides.items():
            if key not in card:
                raise KeyError(f"工卡没有 {key} 这一项。")
            card[key] = value
    _validate(card)
    return card


def _copy(value):
    if isinstance(value, dict):
        return {key: _copy(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_copy(item) for item in value]
    return value


def _validate(card):
    if card["width"] <= 0 or card["height"] <= 0:
        raise ValueError("教学卡尺寸必须为正。")
    half = card["window_half"]
    if half < 1:
        raise ValueError("检查窗半径至少为 1 像素。")
    for index, (x, y) in enumerate(card["spots"]):
        if not (0 <= x < card["width"] and 0 <= y < card["height"]):
            raise ValueError(f"光点 {index} 落在教学卡外。")
        if not (half <= x < card["width"] - half and half <= y < card["height"] - half):
            raise ValueError(f"光点 {index} 的检查窗越界。")
    x0, y0, x1, y1 = card["dark_window"]
    if not (0 <= x0 <= x1 < card["width"] and 0 <= y0 <= y1 < card["height"]):
        raise ValueError("暗底参照窗越界或为空。")
    if not math.isfinite(card["step_length"]) or card["step_length"] <= 0:
        raise ValueError("工卡步长必须为正数。")
    if card["tolerance"] < 0 or card["variance_limit"] < 0:
        raise ValueError("容差与方差上限不可为负。")


def window_rect(card, spot):
    """返回某光点检查窗的含边界整数矩形 [x0, y0, x1, y1]。"""
    x, y = spot
    half = card["window_half"]
    return [x - half, y - half, x + half, y + half]


def step_matrix(card, vector):
    """三闪等亮站位的散布增量 (2/3) v vᵀ，按 [[xx,xy],[xy,yy]] 返回。"""
    vx, vy = vector
    factor = card["moment_factor"]
    return [
        [factor * vx * vx, factor * vx * vy],
        [factor * vx * vy, factor * vy * vy],
    ]
