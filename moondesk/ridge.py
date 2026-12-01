"""月坑直剖线工卡：双灯影线约束求解、复查工单取舍与回片核验。

几何约定（照片已同格、取样站等距，站距取 1 格）：

* 工卡自西向东列出取样站，每站给出至多五个可卡住的整格高度；
* 每张照片对应一侧灯，工卡给出该灯每横走一站的应有上升格数 ``rise``；
* 站 ``i`` 在某灯下定为进影，当且仅当灯侧存在另一站 ``j`` 满足
  ``h[j] - h[i] > rise * |i - j|``，擦边（相等）仍算亮；
* 标了缺拍的站点没有亮暗观察、不参与该灯约束，但其真实高度仍在剖线上，
  仍会挡住身后站点的光；
* 各次拍照模型未动，同一站在西灯、东灯及任何复查照片下共用同一真实高度，
  因此两张照片必须由同一条剖线一起解释，不能逐站各取一个旧解。
"""

from itertools import product

try:  # 工作台运行环境带 Flask 依赖；纯逻辑离线跑测试时退化为本地异常。
    from image_lab.validation import Invalid
except ModuleNotFoundError:  # pragma: no cover - 仅离线环境触发
    class Invalid(ValueError):
        pass

MAX_STATIONS = 6
MAX_LEVELS = 5
LIT_ALIASES = {"lit", "bright", "light", "on", "亮", "受光", "直受光", "明"}
SHADOW_ALIASES = {"shadow", "dark", "off", "影", "阴影", "进影", "挡", "挡住"}
MISSING_ALIASES = {None, "", "missing", "none", "null", "缺", "缺拍", "待证", "未拍"}


def _as_int(value, label):
    if isinstance(value, bool) or not isinstance(value, int):
        raise Invalid(f"{label}必须是整格高度（整数）。")
    if not 0 <= value <= 1000:
        raise Invalid(f"{label}的整格高度须在 0 至 1000 格之间。")
    return value


def _as_rise(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Invalid(f"{label}的每站上升格数必须是数字。")
    if not 0 <= float(value) <= 100:
        raise Invalid(f"{label}的每站上升格数须在 0 至 100 之间。")
    return float(value)


def _observation(value, station_id, side_name):
    if value in MISSING_ALIASES:
        return None
    if isinstance(value, str):
        token = value.strip().lower()
        if token in LIT_ALIASES:
            return "lit"
        if token in SHADOW_ALIASES:
            return "shadow"
        if token in MISSING_ALIASES:
            return None
    raise Invalid(f"{station_id} 的{side_name}灯观察只能是亮、影或缺拍。")


def parse_workcard(payload):
    """校验并归一化工卡。

    归一化后的工卡结构::

        {
          "title": str,
          "stations": [{"id": "S1", "heights": [int...],
                        "west": "lit"|"shadow"|None, "east": ...}],
          "lights": {"west": {"rise": float}, "east": {"rise": float}},
          "recheck": {"full": {"rise": float, "window": [id...]},
                      "window": {"rise": float, "window": [id...]}} | None,
        }
    """
    if not isinstance(payload, dict):
        raise Invalid("工卡必须是对象。")
    title = payload.get("title", "未命名月坑剖线工卡")
    if not isinstance(title, str) or not title.strip() or len(title) > 160:
        raise Invalid("工卡名称须为 1 至 160 字。")
    raw_stations = payload.get("stations")
    if not isinstance(raw_stations, list) or not 1 <= len(raw_stations) <= MAX_STATIONS:
        raise Invalid(f"工卡须列 1 至 {MAX_STATIONS} 个等距取样站。")
    stations = []
    for index, raw in enumerate(raw_stations):
        station_id = f"S{index + 1}"
        if not isinstance(raw, dict):
            raise Invalid(f"{station_id} 的站点记录必须是对象。")
        given_id = raw.get("id")
        if given_id is not None:
            if not isinstance(given_id, str) or not given_id.strip() or len(given_id) > 20:
                raise Invalid(f"{station_id} 的站点编号须为短文字。")
            station_id = given_id.strip()
        heights = raw.get("heights")
        if not isinstance(heights, list) or not 1 <= len(heights) <= MAX_LEVELS:
            raise Invalid(f"{station_id} 须给 1 至 {MAX_LEVELS} 个可卡住的整格高度。")
        normalized_heights = sorted({_as_int(h, f"{station_id} 高度") for h in heights})
        stations.append({
            "id": station_id,
            "heights": normalized_heights,
            "west": _observation(raw.get("west"), station_id, "西"),
            "east": _observation(raw.get("east"), station_id, "东"),
        })
    if len({s["id"] for s in stations}) != len(stations):
        raise Invalid("站点编号不能重复。")
    lights_raw = payload.get("lights")
    if not isinstance(lights_raw, dict):
        raise Invalid("工卡须给出西灯、东灯每横走一站的上升格数。")
    lights = {}
    for side, label in (("west", "西灯"), ("east", "东灯")):
        entry = lights_raw.get(side)
        if not isinstance(entry, dict) or "rise" not in entry:
            raise Invalid(f"工卡缺少{label}的每站上升格数。")
        lights[side] = {"rise": _as_rise(entry["rise"], label)}
    recheck = _parse_recheck(payload.get("recheck"), stations)
    return {"title": title.strip(), "stations": stations, "lights": lights,
            "recheck": recheck}


def _parse_recheck(raw, stations):
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise Invalid("复查组合记录必须是对象。")
    ids = [s["id"] for s in stations]
    index_of = {station_id: i for i, station_id in enumerate(ids)}
    result = {}
    for key, label in (("full", "整槽高角东灯"), ("window", "中部窄窗低角东灯")):
        entry = raw.get(key)
        if not isinstance(entry, dict) or "rise" not in entry:
            raise Invalid(f"复查组合缺少{label}的灯位上升格数。")
        rise = _as_rise(entry["rise"], label)
        window = entry.get("window", ids if key == "full" else None)
        if not isinstance(window, list) or not window:
            raise Invalid(f"{label}须给出实际取景的站点列表。")
        if any(not isinstance(station_id, str) or station_id not in index_of for station_id in window):
            raise Invalid(f"{label}的取景站点必须取自工卡原站。")
        if len(set(window)) != len(window):
            raise Invalid(f"{label}的取景站点不能重复。")
        ordered = sorted(window, key=index_of.get)
        positions = [index_of[station_id] for station_id in ordered]
        if positions != list(range(positions[0], positions[-1] + 1)):
            raise Invalid(f"{label}的取景窗必须是连续站段。")
        result[key] = {"rise": rise, "window": ordered}
    full, narrow = result["full"], result["window"]
    if full["window"] != ids:
        raise Invalid("整槽组合必须覆盖工卡全部原站。")
    if narrow["window"] == ids:
        raise Invalid("窄窗组合必须窄于整槽，至少漏掉两侧各一个原站。")
    if positions_outside_sides(narrow["window"], ids):
        raise Invalid("窄窗只能开在剖线中部，须同时留下西侧与东侧原位。")
    return result


def positions_outside_sides(window, ids):
    """窄窗外是否没有同时保留西、东两侧原位（True 即不合规）。"""
    positions = [ids.index(station_id) for station_id in window]
    leaves_west = min(positions) > 0
    leaves_east = max(positions) < len(ids) - 1
    return not (leaves_west and leaves_east)


def shadowed(profile, index, side, rise):
    """按灯侧影线判断 ``index`` 站是否进影；擦边不算影。"""
    if side == "west":
        blockers = range(0, index)
    elif side == "east":
        blockers = range(index + 1, len(profile))
    else:  # pragma: no cover - 归一化已拦截
        raise Invalid("灯侧只能是 west 或 east。")
    height = profile[index]
    for j in blockers:
        if profile[j] - height > rise * abs(j - index):
            return True
    return False


def _matches_light(profile, stations, side, rise):
    for i, station in enumerate(stations):
        observed = station[side]
        if observed is None:
            continue
        is_shadow = shadowed(profile, i, side, rise)
        if observed == "shadow" and not is_shadow:
            return False
        if observed == "lit" and is_shadow:
            return False
    return True


def _matches_extra(profile, card, extra):
    """把复查回片等额外东灯观察叠到同一剖线上检验，缺拍/未读站不约束。"""
    if not extra:
        return True
    index_of = {station["id"]: i for i, station in enumerate(card["stations"])}
    rise = extra["rise"]
    for station_id, token in extra.get("observations", {}).items():
        if token is None:
            continue
        is_shadow = shadowed(profile, index_of[station_id], "east", rise)
        if (token == "shadow") != is_shadow:
            return False
    return True


def profiles_for_light(card, side):
    """枚举只满足某一侧灯全部有效观察的剖线（缺拍站不约束）。"""
    rise = card["lights"][side]["rise"]
    levels = [station["heights"] for station in card["stations"]]
    return [profile for profile in product(*levels)
            if _matches_light(profile, card["stations"], side, rise)]


def feasible_profiles(card, extra=None):
    """枚举同时满足西灯、东灯及任何合证复查观察的共用真实剖线。"""
    west = set(profiles_for_light(card, "west"))
    east = set(profiles_for_light(card, "east"))
    joint = west & east
    if extra is not None:
        joint = {profile for profile in joint if _matches_extra(profile, card, extra)}
    return sorted(joint), sorted(west), sorted(east)


def station_summary(card, profiles):
    """对一组剖线逐站给出可取高度与范围。"""
    summary = []
    for i, station in enumerate(card["stations"]):
        allowed = sorted({profile[i] for profile in profiles})
        summary.append({
            "id": station["id"],
            "card_heights": station["heights"],
            "allowed": allowed,
            "minimum": allowed[0] if allowed else None,
            "maximum": allowed[-1] if allowed else None,
            "fixed": allowed[0] if len(allowed) == 1 else None,
        })
    return summary


def _profile_named(profile, card):
    return {station["id"]: height for height, station in zip(profile, card["stations"])}


def classify_contradiction(card, west_profiles, east_profiles, joint_profiles):
    """把空交集分成逐站高度断档与跨站影线耦合两类。"""
    if joint_profiles:
        return []
    west_summary = station_summary(card, west_profiles)
    east_summary = station_summary(card, east_profiles)
    point_gaps = []
    for west_row, east_row in zip(west_summary, east_summary):
        if not west_row["allowed"] or not east_row["allowed"]:
            continue
        if not set(west_row["allowed"]) & set(east_row["allowed"]):
            point_gaps.append({
                "id": west_row["id"],
                "west_range": [west_row["minimum"], west_row["maximum"]],
                "east_range": [east_row["minimum"], east_row["maximum"]],
            })
    if point_gaps:
        kind = "point"
        message = "各张照片单独都讲得通，但下列站点两边允许高度没有交集，拼不出同一地形。"
    else:
        kind = "coupling"
        message = ("各站高度范围在两张照片间都有交集，却没有任何一条剖线能同时满足"
                   "两边的全部亮暗边界：矛盾来自跨站影线耦合，而非单点高度。")
    return [{"kind": kind, "message": message, "stations": point_gaps}]


def solve(card, extra=None):
    """求双灯共用剖线，并分别解释西、东两张照片与矛盾位置。

    ``extra`` 为已合证复查回片的东灯观察（含该次灯位 rise），与原证取交集。
    """
    joint, west_only, east_only = feasible_profiles(card, extra)
    west_summary = station_summary(card, west_only)
    east_summary = station_summary(card, east_only)
    joint_summary = station_summary(card, joint)
    contradictions = classify_contradiction(card, west_only, east_only, joint)
    if extra is not None and not joint and not contradictions[0]["stations"]:
        contradictions[0]["message"] = ("叠入合证复查观察后没有任何原允许剖线存活，"
                                        "回片与原证冲突，原证结论保留待人工复核。")
    listed = [_profile_named(profile, card) for profile in joint]
    return {
        "feasible": bool(joint),
        "profile_count": len(joint),
        "profiles": listed,
        "truncated": False,
        "west": {"profile_count": len(west_only), "stations": west_summary},
        "east": {"profile_count": len(east_only), "stations": east_summary},
        "joint_stations": joint_summary,
        "fixed_stations": [row["id"] for row in joint_summary if row["fixed"] is not None],
        "contradictions": contradictions,
    }


def predict_option(card, profiles, option):
    """预估某个复查组合对当前可行剖线集的分辨力。

    窄窗只限定相机拍到的站，不遮灯：影线判断始终使用整条剖线，
    窗外真实地形仍会挡住窗内站点。
    """
    ids = [station["id"] for station in card["stations"]]
    index_of = {station_id: i for i, station_id in enumerate(ids)}
    window = option["window"]
    rise = option["rise"]
    groups = {}
    for profile in profiles:
        signature = tuple(
            "shadow" if shadowed(profile, index_of[station_id], "east", rise) else "lit"
            for station_id in window
        )
        groups.setdefault(signature, []).append(profile)
    group_sizes = sorted((len(members) for members in groups.values()), reverse=True)
    all_lit = tuple(["lit"] * len(window))
    return {
        "lamp_side": "east",
        "rise": rise,
        "window": window,
        "window_count": len(window),
        "signature_count": len(groups),
        "worst_case_remaining": group_sizes[0],
        "best_case_remaining": group_sizes[-1],
        "can_pin_single": any(size == 1 for size in group_sizes),
        "all_lit_outcome_remaining": len(groups.get(all_lit, ())),
        "all_lit_possible": all_lit in groups,
    }


def plan_recheck(card, solution):
    """在两种前台组合只能实拍一次的前提下决定本次保住哪条证。"""
    if not solution["feasible"]:
        raise Invalid("原工卡本身已无兼容剖线，应先处理矛盾，不能再开复查工单。")
    if card.get("recheck") is None:
        raise Invalid("工卡未登记整槽高角东灯与窄窗低角东灯两种组合，无法开复查工单。")
    profiles = [tuple(profile[station["id"]] for station in card["stations"])
                for profile in solution["profiles"]]
    full_card = card["recheck"]["full"]
    narrow_card = card["recheck"]["window"]
    full = predict_option(card, profiles, full_card)
    narrow = predict_option(card, profiles, narrow_card)
    already_fixed = solution["profile_count"] == 1

    full["guarantees"] = [
        "整条剖线的每个原站都在取景内，复查后各原站均有实际原像。",
        "回片亮暗由同一条原允许剖线解释时，可按全槽名义核对整条影线。",
    ]
    full["limits"] = [
        "高角灯光线陡、影线区分力弱；若整槽回片全亮，可行剖线可能一条也减不掉。",
        f"最坏情况下仍剩 {full['worst_case_remaining']} 条候选剖线。",
    ]
    narrow["guarantees"] = [
        f"低角东灯影线更长，窗内 {len(narrow['window'])} 站的亮暗边界更锐利。",
        "窗外形变不遮灯，窗内观察仍按整条真实地形算影，证据口径与原工卡一致。",
    ]
    narrow["limits"] = [
        f"取景窗外的原站没有新原像，两侧原位交不齐，不能用全槽名义放行。",
        f"最坏情况下仍剩 {narrow['worst_case_remaining']} 条候选剖线；"
        "只有新旧交集仅剩一条时才能签定形。",
    ]

    if already_fixed:
        chosen, rule = "full", "原工卡可行剖线已仅剩一条，定形证据已足，复查只欠全槽实证覆盖。"
    elif narrow["worst_case_remaining"] < full["worst_case_remaining"]:
        chosen = "window"
        rule = ("窄窗低角方案的最坏剩余候选数严格小于整槽高角方案，"
                "用一次性实拍窗口换取最大的缩解能力。")
    else:
        chosen = "full"
        rule = ("窄窗方案的最坏剩余候选数并不严格优于整槽方案，"
                "不值得牺牲两侧原站的实际复拍覆盖，保留整槽实证。")

    not_guaranteed = {
        "full": [
            "不保证缩小原地形：整槽全亮时候选剖线数可能不变。",
            "不保证各站高度被单独定形，定形仍以新旧交集是否仅剩一条为准。",
        ],
        "window": [
            "不保证窗外侧原站拿到新原像，两侧原位继续待证。",
            "不保证全槽放行；即便窗内缩到唯一，也只能按新旧共同交集定形。",
            "不保证实际回片一定落在最有利的亮暗组合上，最坏模糊度仍存在。",
        ],
    }[chosen]
    return {
        "options": {"full": full, "window": narrow},
        "decision": {
            "chosen": chosen,
            "rule": rule,
            "guaranteed": (full if chosen == "full" else narrow)["guarantees"],
            "not_guaranteed": not_guaranteed,
            "rejected": "window" if chosen == "full" else "full",
        },
    }


def verify_return(card, solution, plan, payload):
    """核验回片随片记录，只在灯位、站位全合时才让回片消耗原证。"""
    if not isinstance(payload, dict):
        raise Invalid("回片记录必须是对象。")
    chosen_key = plan["decision"]["chosen"]
    chosen = plan["options"][chosen_key]
    lamp = payload.get("lamp")
    lamp_match = (
        isinstance(lamp, dict)
        and lamp.get("side") == "east"
        and isinstance(lamp.get("rise"), (int, float))
        and not isinstance(lamp.get("rise"), bool)
        and abs(float(lamp["rise"]) - chosen["rise"]) <= 1e-9
    )
    actual_window = payload.get("window")
    window_match = (
        isinstance(actual_window, list)
        and sorted(map(str, actual_window)) == sorted(chosen["window"])
        and len(set(actual_window)) == len(actual_window)
    )
    checks = {"plan_id": payload.get("plan_id"), "lamp_match": lamp_match,
              "window_match": window_match}
    if not lamp_match or not window_match:
        return {
            "status": "rejected",
            "checks": checks,
            "accepted": False,
            "consumed": False,
            "message": "实际灯位或站位与工单选定组合不合，本回片拒收，原证结论一条也不消耗。",
            "before_count": solution["profile_count"],
            "after_count": solution["profile_count"],
            "fixed": False,
        }

    readings = payload.get("observations", {})
    if not isinstance(readings, dict):
        raise Invalid("回片观察必须按站点给出亮或影。")
    index_of = {station["id"]: i for i, station in enumerate(card["stations"])}
    window_set = set(chosen["window"])
    normalized = {}
    for station_id, value in readings.items():
        if station_id not in index_of:
            raise Invalid(f"回片出现工卡外站点 {station_id}。")
        if station_id not in window_set:
            raise Invalid(f"{station_id} 不在本次实拍取景窗内，窄窗外站点没有原像、不得代填。")
        token = _observation(value, station_id, "复查东")
        if token is not None:
            normalized[station_id] = token
    unobserved_window = [station_id for station_id in chosen["window"]
                         if station_id not in normalized]
    survivors = []
    for named in solution["profiles"]:
        profile = tuple(named[station["id"]] for station in card["stations"])
        ok = True
        for station_id, token in normalized.items():
            is_shadow = shadowed(profile, index_of[station_id], "east", chosen["rise"])
            if (token == "shadow") != is_shadow:
                ok = False
                break
        if ok:
            survivors.append(profile)

    if not survivors:
        status, message = "contradiction", (
            "灯位站位虽合，但没有任何一条原允许剖线能同时解释全部有原像站点，"
            "回片与原证冲突；原证结论保留待人工复核，不被本回片消耗。")
    elif len(survivors) == 1:
        status, message = "fixed", "新旧证据共同只剩一条剖线，可签定形。"
    elif len(survivors) < solution["profile_count"]:
        status, message = "narrowed", "回片按实证缩小了原解，但仍多于一条，不能定形。"
    else:
        status, message = "confirmed", "回片与原证一致，但没有排除任何旧解，原地形模糊度不变。"
    after_summary = station_summary(card, survivors)
    fixed = status == "fixed"
    if fixed and chosen_key == "window":
        message += " 本单为中部窄窗复拍，定形来自新旧交集，不得按全槽复拍名义放行。"
    return {
        "status": status,
        "checks": checks,
        "accepted": True,
        # 只有真正缩小或定形原解才算消耗原证；确认与冲突都保留原结论。
        "consumed": status in ("fixed", "narrowed"),
        "message": message,
        "used_option": chosen_key,
        "observed_stations": sorted(normalized, key=index_of.get),
        "normalized_observations": {
            station_id: normalized[station_id]
            for station_id in sorted(normalized, key=index_of.get)
        },
        "unobserved_window_stations": unobserved_window,
        "before_count": solution["profile_count"],
        "after_count": len(survivors),
        "fixed": fixed,
        "fixed_profile": _profile_named(survivors[0], card) if fixed else None,
        "stations": after_summary,
        "missing_stations": [row["id"] for row in after_summary if not row["allowed"]],
    }


SAMPLE_CARD = {
    "title": "月坑教学模型直剖线 · 西东双灯工卡",
    "stations": [
        {"id": "S1", "heights": [1, 2, 3], "west": "lit", "east": "shadow"},
        {"id": "S2", "heights": [1, 2, 3], "west": "lit", "east": "lit"},
        {"id": "S3", "heights": [0, 1, 2], "west": None, "east": "lit"},
        {"id": "S4", "heights": [0, 1, 2], "west": "shadow", "east": "lit"},
        {"id": "S5", "heights": [1, 2, 3], "west": "lit", "east": "lit"},
    ],
    "lights": {"west": {"rise": 1.0}, "east": {"rise": 1.0}},
    "recheck": {
        "full": {"rise": 0.5, "window": ["S1", "S2", "S3", "S4", "S5"]},
        "window": {"rise": 1.5, "window": ["S2", "S3", "S4"]},
    },
}
