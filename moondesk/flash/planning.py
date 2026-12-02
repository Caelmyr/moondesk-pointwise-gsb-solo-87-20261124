"""装台规划：在工卡步长下选择共用步向量并给出清晰度承诺。

月面横纹要保竖向清晰（新增竖方差 (2/3)v_y² 不超上限），竖纹要保横向清晰
（新增横方差 (2/3)v_x² 不超上限）。两上限都等于 7 像素²而步长为 5 时，
(2/3)·25 ≈ 16.67 > 7，任何方向都无法同时保住两组；轴向移动把涂宽集中到
一个方向，使另一组完全不受新增方差影响，是可承诺的最优选择。
"""

import math

from .cards import step_matrix

AXIS_CANDIDATES = (
    {"key": "horizontal", "vector": None, "label": "沿 x 轴平移"},
    {"key": "vertical", "vector": None, "label": "沿 y 轴平移"},
)


def _direction_pass(card, vector):
    matrix = step_matrix(card, vector)
    added_x, added_y = matrix[0][0], matrix[1][1]
    limit = card["variance_limit"]
    return {
        "vector": [round(vector[0], 5), round(vector[1], 5)],
        "length": round(math.hypot(*vector), 5),
        "added_var_x": round(added_x, 5),
        "added_var_y": round(added_y, 5),
        "added_cov_xy": round(matrix[0][1], 5),
        # 竖纹靠横向清晰：横方差不超限则竖纹可辨。
        "vertical_texture_kept": added_x <= limit + 1e-12,
        # 横纹靠竖向清晰：竖方差不超限则横纹可辨。
        "horizontal_texture_kept": added_y <= limit + 1e-12,
        "limit": limit,
    }


def plan_motion(card, preferred="horizontal"):
    """返回轴向候选评估与选中的装台方案。"""
    length = card["step_length"]
    candidates = [
        ("horizontal", (length, 0.0), "沿 x 轴平移"),
        ("vertical", (0.0, length), "沿 y 轴平移"),
    ]
    evaluations = []
    for key, vector, label in candidates:
        evaluation = _direction_pass(card, vector)
        evaluation.update(key=key, label=label)
        evaluations.append(evaluation)
    both_kept = [item for item in evaluations if item["vertical_texture_kept"]
                 and item["horizontal_texture_kept"]]
    chosen_key = preferred if preferred in {item["key"] for item in evaluations} else evaluations[0]["key"]
    chosen = next(item for item in evaluations if item["key"] == chosen_key)
    can_keep_both = bool(both_kept)
    if can_keep_both:
        promise = {
            "status": "both",
            "kept_textures": ["horizontal", "vertical"],
            "smeared_textures": [],
            "summary": "该步向量同时保住横纹与竖纹清晰度。",
        }
    else:
        kept = []
        smeared = []
        if chosen["horizontal_texture_kept"]:
            kept.append("horizontal")
        else:
            smeared.append("horizontal")
        if chosen["vertical_texture_kept"]:
            kept.append("vertical")
        else:
            smeared.append("vertical")
        promise = {
            "status": "partial",
            "kept_textures": kept,
            "smeared_textures": smeared,
            "summary": _summary(chosen),
        }
    return {
        "step_length": length,
        "variance_limit": card["variance_limit"],
        "can_keep_both": can_keep_both,
        "candidates": evaluations,
        "chosen": chosen,
        "promise": promise,
    }


def _summary(chosen):
    names = {"horizontal": "横纹（保竖向清晰）", "vertical": "竖纹（保横向清晰）"}
    kept = "、".join(names[key] for key in
                     (("horizontal",) if chosen["horizontal_texture_kept"] else ())
                     + (("vertical",) if chosen["vertical_texture_kept"] else ()))
    smeared = "、".join(names[key] for key in
                        (() if chosen["horizontal_texture_kept"] else ("horizontal",))
                        + (() if chosen["vertical_texture_kept"] else ("vertical",)))
    return f"可交：{kept or '无'}；会被涂宽：{smeared or '无'}。"


def promise_holds(card, vector, promise):
    """核签时检查某个实际相容向量是否兑现原单承诺。"""
    evaluation = _direction_pass(card, vector)
    for key in promise.get("kept_textures", []):
        if key == "horizontal" and not evaluation["horizontal_texture_kept"]:
            return False
        if key == "vertical" and not evaluation["vertical_texture_kept"]:
            return False
    return True
