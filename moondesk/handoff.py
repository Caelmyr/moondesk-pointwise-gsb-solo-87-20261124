"""同一原照三档检视门槛下，水平剖线亮纹的复找号与当场交接条。

规则要点（与月面工作台的约定一致）：
- 三份存档必须是同一张原片、同一条同向同端点的水平短剖线，只允许亮度门槛不同。
- 亮站只取剖线上“月盘内且高于该档门槛”的源像素；连续亮站算一纹。
- 第一档自左向右给各纹发原始号；之后每一档对每一段当场签一张交接条：
  * 恰好一个旧号有共同实站 -> 具名条（只替那一个旧号过站，不可倒签）；
  * 多个旧号有共同实站（几纹合一）-> 合源条，把各来路号连同其实站一起留给下一档，
    合源条不能冒作某一枚号的现场凭据；
  * 没有任何共同实站 -> 另起新号，绝不拿插值接上。
- 一个号要“续过三档”，必须同一个原片位置在三档都落在该号所认的亮纹里。
- 中档亮纹的峰值：只有该纹全部并列最高点都在某号三档有据的原位内、且没有别支
  也能认领，才能记为该号的个体读数；否则只记中档合纹读数并指出峰的位置。
- 本模块只描述同一照片在不同检视门槛下的图面归类，不把门槛变化说成天体亮度变化。
"""

from copy import deepcopy

from image_lab.validation import Invalid


SLIP_NAMED = "named"          # 具名条：替唯一旧号过站
SLIP_COLLECTIVE = "collective"  # 合源条：几纹合一，来路一起留给下一档
SLIP_NEW = "new"              # 新号条：没有共同实站，另起号
SLIP_LABELS = {
    SLIP_NAMED: "具名条",
    SLIP_COLLECTIVE: "合源条",
    SLIP_NEW: "新号条",
}


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _station_key(station):
    return station["x"], station["y"]


def _sorted_stations(stations):
    return sorted(stations, key=lambda station: (station["y"], station["x"]))


def _check_report_shape(report, label):
    if not isinstance(report, dict):
        raise Invalid(f"{label}不是有效的检查存档。")
    if report.get("mode") != "profile":
        raise Invalid(f"{label}不是亮度剖线存档，不能用于亮纹复找。")
    settings = report.get("settings")
    rows = report.get("rows")
    if not isinstance(settings, dict) or not isinstance(rows, list):
        raise Invalid(f"{label}的剖线存档结构不完整。")
    line = settings.get("line")
    if not isinstance(line, list) or len(line) != 4 or not all(_is_int(v) for v in line):
        raise Invalid(f"{label}缺少有效的剖线端点。")
    return settings, rows, line


def _common_basis(reports):
    if not isinstance(reports, (list, tuple)) or len(reports) != 3:
        raise Invalid("亮纹复找交接需要恰好三份剖线存档（低、中、高三档）。")
    basis = None
    thresholds = []
    for index, report in enumerate(reports):
        label = f"第{index + 1}份存档"
        settings, rows, line = _check_report_shape(report, label)
        x0, y0, x1, y1 = line
        if y0 != y1:
            raise Invalid("交接剖线必须是同一行的水平短剖线。")
        if x0 == x1:
            raise Invalid("交接剖线必须有正长度。")
        light = settings.get("light")
        if not isinstance(light, str):
            raise Invalid(f"{label}缺少源照片标识。")
        source_hash = (((report.get("sources") or {}).get(light) or {}).get("hash"))
        if not isinstance(source_hash, str):
            raise Invalid(f"{label}缺少原片指纹，无法确认是同一张原照。")
        threshold = settings.get("threshold")
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
            raise Invalid(f"{label}缺少有效的亮度门槛。")
        current = {
            "line": tuple(line), "light": light, "source_hash": source_hash,
            "width": report.get("width"), "height": report.get("height"),
        }
        if basis is None:
            basis = current
        else:
            for key in ("line", "light", "source_hash", "width", "height"):
                if basis[key] != current[key]:
                    raise Invalid(
                        "三份存档必须来自同一张原照、同一光源图层，且剖线端点与尺寸完全一致。")
        thresholds.append(threshold)
        for row in rows:
            if not isinstance(row, dict) or not _is_int(row.get("x")) or not _is_int(row.get("y")):
                raise Invalid(f"{label}的剖线采样点缺少整像素坐标。")
            if not isinstance(row.get("in_disk"), bool) or not isinstance(row.get("bright"), bool):
                raise Invalid(f"{label}的剖线采样点缺少盘内/亮区归类。")
            if not isinstance(row.get("luma"), (int, float)):
                raise Invalid(f"{label}的剖线采样点缺少亮度读数。")
    if len(set(thresholds)) != 3:
        raise Invalid("三份存档必须使用三个不同的检视门槛。")
    return basis, thresholds


def extract_runs(report):
    """把一份剖线存档归并成若干亮纹：盘内且高于门槛的连续亮站为一纹。"""
    settings, rows, _ = _check_report_shape(report, "剖线存档")
    threshold = settings["threshold"]
    ordered = sorted(rows, key=lambda row: (row["y"], row["x"]))
    runs = []
    current = None
    last_bright = None
    for row in ordered:
        if not (row["in_disk"] and row["bright"]):
            continue
        station = {
            "x": int(row["x"]), "y": int(row["y"]),
            "luma": round(float(row["luma"]), 2),
        }
        # 连续亮站：必须与上一个亮站相邻（同行且 x 相接）；隔了暗站即另起一纹。
        contiguous = (
            last_bright is not None
            and station["y"] == last_bright[1] and station["x"] == last_bright[0] + 1
        )
        if current is None or not contiguous:
            current = {"index": len(runs) + 1, "stations": [], "luma": {}}
            runs.append(current)
        current["stations"].append(station)
        current["luma"][f"{station['x']},{station['y']}"] = station["luma"]
        last_bright = (station["x"], station["y"])
    for run in runs:
        run["station_set"] = {_station_key(station) for station in run["stations"]}
        run["threshold"] = threshold
    return runs


def _sorted_keys(keys):
    return sorted(keys, key=lambda key: (key[1], key[0]))


def _station_dicts(keys):
    return [{"x": x, "y": y} for x, y in _sorted_keys(keys)]


def _make_slip(slip_id, tier, run_index, kind, origins, evidence, number):
    return {
        "id": slip_id,
        "tier": tier,
        "run_index": run_index,
        "kind": kind,
        "kind_label": SLIP_LABELS[kind],
        "origins": list(origins),
        "evidence_stations": _station_dicts(evidence),
        "number": number,
    }


def _issue_slips(prev_runs, current_runs, tier, registry):
    """为当前档每一段签一张当场生效的交接条，并登记当前段的来路号集合。

    候选旧号按“该号在上一档有据的原位”与当前段求共同实站，而不是只看上一段
    挂了哪些号：这样合纹再分开时，各分裂段才能凭各自的共同实站找回旧号。
    """
    slips = []
    slip_seq = 1
    for run in current_runs:
        candidates = []
        seen_numbers = set()
        for previous in prev_runs:
            for number in previous["origin_numbers"]:
                if number in seen_numbers:
                    continue
                seen_numbers.add(number)
                overlap = run["station_set"] & registry["evidence"][number][tier - 1]
                if overlap:
                    candidates.append((number, set(overlap)))
        if not candidates:
            # 没有共同实站：另起号，禁止插值续号
            number = registry["next"]
            registry["next"] += 1
            registry["evidence"][number] = {1: set(), 2: set(), 3: set()}
            slip = _make_slip(f"T{tier}-S{slip_seq}", tier, run["index"],
                              SLIP_NEW, [], run["station_set"], number)
            run["origin_numbers"] = [number]
            run["claims"] = {number: set(run["station_set"])}
        elif len(candidates) == 1:
            # 唯一旧号有共同实站：具名条，整段归这一个旧号，条只替它过站
            number, overlap = candidates[0]
            slip = _make_slip(f"T{tier}-S{slip_seq}", tier, run["index"],
                              SLIP_NAMED, [number], overlap, number)
            run["origin_numbers"] = [number]
            run["claims"] = {number: set(run["station_set"])}
        else:
            # 几纹合一：合源条。各来路只认领各自有共同实站的部分，桥接站不属于
            # 任何旧号；合源条不冒任一号的现场凭据，只把来路留给下一档。
            candidates.sort(key=lambda item: item[0])
            origins = [number for number, _ in candidates]
            union = set()
            claims = {}
            for number, overlap in candidates:
                union.update(overlap)
                claims[number] = set(overlap)
            slip = _make_slip(f"T{tier}-S{slip_seq}", tier, run["index"],
                              SLIP_COLLECTIVE, origins, union, None)
            run["origin_numbers"] = origins
            run["claims"] = claims
        slips.append(slip)
        slip_seq += 1
    return slips


def _accumulate_evidence(runs, tier, registry):
    """按各段认领结果把实站记入来路号本档证据；合源段只记各自共同实站。"""
    for run in runs:
        for number, stations in run["claims"].items():
            registry["evidence"][number][tier].update(stations)


def _peak_readings(tier2_runs, registry):
    """中档各纹的峰值归属：个体读数或中档合纹读数。

    - 中档段本身是几纹合一（多个来路号）：峰属合纹本体，任何一枚号都不能独占，
      只出中档合纹读数并指出峰在哪；
    - 中档段只有一个来路号：该纹全部并列最高点都落在这个号三档有据的原位内、
      且没有别支也能认领时，才记为该号的个体读数，否则仍只记合纹读数。
    """
    readings = []
    for run in tier2_runs:
        peak_luma = max(station["luma"] for station in run["stations"])
        peak_stations = [station for station in run["stations"]
                         if station["luma"] == peak_luma]
        peak_keys = {_station_key(station) for station in peak_stations}
        owners = list(run["origin_numbers"])
        eligible = []
        if len(owners) == 1:
            number = owners[0]
            evidence = registry["evidence"][number]
            three_tier = evidence[1] & evidence[2] & evidence[3]
            if all(evidence[tier] for tier in (1, 2, 3)) and peak_keys <= three_tier:
                # 单来路段不存在别支；确认无其他号的三档原位盖住峰站
                rivals = [
                    other for other in registry["evidence"]
                    if other != number
                    and peak_keys <= (
                        registry["evidence"][other][1]
                        & registry["evidence"][other][2]
                        & registry["evidence"][other][3])
                ]
                if not rivals:
                    eligible.append(number)
        if len(eligible) == 1:
            owner = eligible[0]
            reading = {
                "tier2_run_index": run["index"],
                "kind": "individual",
                "kind_label": "个体读数",
                "number": owner,
                "peak_luma": peak_luma,
                "peak_stations": _station_dicts(peak_keys),
            }
        else:
            # 合纹或证据不足：只标合纹读数，指出峰在哪，不算到某个号头上
            if len(owners) > 1:
                reason = "几纹合一，峰值属于合纹本体，不能由单一号独占"
            else:
                reason = "该号没有三档共同原位盖住全部并列最高点，不能把峰值记到它头上"
            reading = {
                "tier2_run_index": run["index"],
                "kind": "merged",
                "kind_label": "中档合纹读数",
                "numbers": owners,
                "peak_luma": peak_luma,
                "peak_stations": _station_dicts(peak_keys),
                "reason": reason,
            }
        readings.append(reading)
    return readings


def build_ledger(reports, report_ids, panel):
    """依三份剖线存档构建完整的复找号交接账本。"""
    basis, thresholds = _common_basis(reports)
    if not isinstance(report_ids, (list, tuple)) or len(report_ids) != 3:
        raise Invalid("需要三份存档各自的存档号。")
    if len(set(report_ids)) != 3:
        raise Invalid("三份存档不能重复。")
    runs_by_tier = [extract_runs(report) for report in reports]

    registry = {"next": 1, "evidence": {}}
    # 第一档：自左向右编号
    for run in runs_by_tier[0]:
        number = registry["next"]
        registry["next"] += 1
        run["origin_numbers"] = [number]
        run["claims"] = {number: set(run["station_set"])}
        registry["evidence"][number] = {1: set(run["station_set"]), 2: set(), 3: set()}
    tier1_numbers = [run["origin_numbers"][0] for run in runs_by_tier[0]]

    slips_t2 = _issue_slips(runs_by_tier[0], runs_by_tier[1], 2, registry)
    _accumulate_evidence(runs_by_tier[1], 2, registry)
    slips_t3 = _issue_slips(runs_by_tier[1], runs_by_tier[2], 3, registry)
    _accumulate_evidence(runs_by_tier[2], 3, registry)

    numbers = []
    for number in range(1, registry["next"]):
        evidence = registry["evidence"][number]
        survives = all(evidence[tier] for tier in (1, 2, 3))
        numbers.append({
            "number": number,
            "survives_three_tiers": survives,
            "status_label": "续过三档" if survives else "未能续过三档",
            "evidence": {
                str(tier): _station_dicts(evidence[tier])
                for tier in (1, 2, 3)
            },
        })

    def serialize_runs(runs):
        return [{
            "index": run["index"],
            "threshold": run["threshold"],
            "origin_numbers": list(run["origin_numbers"]),
            "stations": _sorted_stations(deepcopy(run["stations"])),
        } for run in runs]

    return {
        "panel_id": panel.get("id"),
        "title": panel.get("title"),
        "source": {
            "light": basis["light"],
            "source_hash": basis["source_hash"],
            "line": list(basis["line"]),
            "width": basis["width"],
            "height": basis["height"],
        },
        "reports": [
            {"report_id": report_ids[i], "tier": i + 1, "threshold": thresholds[i]}
            for i in range(3)
        ],
        "threshold_note": "三档只是同一张照片的不同检视门槛，亮纹分合是门槛变化，不是天体变亮。",
        "tier1_numbers": tier1_numbers,
        "runs": {str(i + 1): serialize_runs(runs_by_tier[i]) for i in range(3)},
        "slips": {"2": slips_t2, "3": slips_t3},
        "numbers": numbers,
        "peak_readings": _peak_readings(runs_by_tier[1], registry),
    }


def _slip_buckets(ledger):
    slips = ledger["slips"]
    for tier in (2, 3, "2", "3"):
        if tier in slips:
            yield slips[tier]


def find_slip(ledger, slip_id):
    for bucket in _slip_buckets(ledger):
        for slip in bucket:
            if slip["id"] == slip_id:
                return slip
    raise Invalid("找不到这张交接条。")


def find_number(ledger, number):
    for entry in ledger["numbers"]:
        if entry["number"] == number:
            return entry
    raise Invalid("找不到这个复找号。")


def number_slips(ledger, number):
    """重开时查回：该号在各档被签给了哪些条、哪些站能证明它。"""
    find_number(ledger, number)
    found = []
    for bucket in _slip_buckets(ledger):
        for slip in bucket:
            if number in slip["origins"] or slip.get("number") == number:
                found.append(slip)
    return found
