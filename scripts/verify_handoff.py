"""用确定性合成档案验证亮纹复找号与交接条规则。

场景（同一原照、同一条水平剖线 y=10，x=0..29，仅门槛不同）：
  月盘外接框排除 x0、x1；亮度序列：x0 盘外亮（不计数）；x2..29 盘内，其中
    纹A 站 x3..6    luma 80/90/68/85（x5=68 在高档 70 掉队）
    谷桥 x7..9     luma 50（高档暗、中档亮 -> 中档把 A、B 连成一纹）
    纹B 站 x10..13  luma 72/95/72/88
    暗谷 x14..16    luma 30
    纹C 站 x17..20  luma 55/75/55/60（高档只剩峰值 x18，中档为整段）
    x21..23 暗，x24=48 只在门槛降低到中档时点亮（无来路的新号），其余盘内站暗
  门槛：t1=66（三纹分离）、t2=45（A、B 合一；C 独立；新点亮 x24 另起号）、t3=70（再分开）
  注：门槛升高时亮站单调收缩，故第三档只会分裂/消失，不会凭空出现新纹；新号只在降档时产生。
"""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "/workspace")

from PIL import Image

from moondesk import analysis, handoff
from moondesk.store import Library

W, H = 32, 20
LINE = [0, 10, 29, 10]
LUMA = [120, 20, 20, 80, 90, 68, 85, 50, 50, 50,
        72, 95, 72, 88, 30, 30, 30, 55, 75, 55,
        60, 20, 20, 20, 48, 20, 20, 20, 20, 20, 20, 20]


def make_image():
    image = Image.new("RGB", (W, H))
    pixels = image.load()
    for x, value in enumerate(LUMA):
        for y in range(H):
            pixels[x, y] = (value, value, value)
    return image


def settings_for(threshold):
    return {
        "light": "a", "threshold": threshold, "arcsec_per_pixel": 1, "sun_side": "left",
        "inspect": [0, 0, W, H], "disk": [2, 0, W, H],
        "bright": [2, 0, 3, 1], "dark": [0, 0, 1, 1], "line": LINE,
    }


def main():
    with tempfile.TemporaryDirectory() as tmp:
        library = Library(Path(tmp) / "obs")
        panel = library.create("规则验证观测", {"a": (make_image(), "probe.png")},
                               settings_for(66))
        reports = []
        for threshold in (66, 45, 70):
            settings = settings_for(threshold)
            result = analysis.report(library, panel, settings, "profile")
            _, saved = library.retain(panel["id"], panel["revision"], result)
            panel = library.panel(panel["id"])
            reports.append(saved)

        ledger = handoff.build_ledger(
            reports, [report["id"] for report in reports], panel)

        failures = []

        def check(name, condition, detail=""):
            status = "PASS" if condition else "FAIL"
            print(f"[{status}] {name}" + (f" -> {detail}" if detail and not condition else ""))
            if not condition:
                failures.append(name)

        runs = ledger["runs"]
        # 第一档三纹：1、2、3
        check("第一档三纹分离并自左向右编号",
              [r["origin_numbers"] for r in runs["1"]] == [[1], [2], [3]])
        check("盘外亮站 x0 不计入亮纹",
              all(station["x"] != 0 for run in runs["1"] for station in run["stations"]))
        check("第一档纹站范围（纹C 在 66 门槛下只剩峰值 x18）",
              [[s["x"] for s in r["stations"]] for r in runs["1"]]
              == [[3, 4, 5, 6], [10, 11, 12, 13], [18]])

        # 第二档：A+B 合纹（号1、2），C 独立（号3）；x24 也在中档亮但不影响前两段
        t2 = runs["2"]
        check("第二档 A、B 合一、C 独立",
              [r["origin_numbers"] for r in t2] == [[1, 2], [3], [4]])
        slips2 = {s["kind"]: s for s in ledger["slips"]["2"]}
        check("第二档对合纹签发合源条而非具名条",
              slips2["collective"]["origins"] == [1, 2]
              and slips2["collective"]["number"] is None)
        check("合源条只带共同实站（A 3-6、B 10-13，不含中档桥站 7-9）",
              [s["x"] for s in slips2["collective"]["evidence_stations"]]
              == [3, 4, 5, 6, 10, 11, 12, 13])
        check("中档合纹本体含桥站 x3..13",
              [s["x"] for s in t2[0]["stations"]] == list(range(3, 14)))
        check("第二档独立纹拿具名条且只替旧号3",
              slips2["named"]["number"] == 3 and slips2["named"]["origins"] == [3])
        check("第二档无来路的 x24 当场另起号4（新号条）",
              slips2["new"]["number"] == 4 and slips2["new"]["origins"] == [])
        check("一段只发一张条（第二档三段三张）", len(ledger["slips"]["2"]) == 3)

        # 第三档（门槛再升高）：合纹再分开，号1、2 凭各自共同实站被找回；
        # 纹A 因 x5=68 掉队而裂成两段，两段都具名给号1；号3 缩成峰值 x18；号4 消失。
        t3 = runs["3"]
        check("第三档再分开并凭共同实站找回旧号（号1裂成两段仍同号）",
              [r["origin_numbers"] for r in t3] == [[1], [1], [2], [3]])
        kinds3 = [(s["run_index"], s["kind"], s.get("number"), s["origins"])
                  for s in ledger["slips"]["3"]]
        check("第三档四张具名条，各只替一个旧号、无倒签",
              kinds3 == [(1, "named", 1, [1]), (2, "named", 1, [1]),
                         (3, "named", 2, [2]), (4, "named", 3, [3])])
        check("第三档具名条只带该号与上段的共同实站",
              [s["x"] for s in ledger["slips"]["3"][0]["evidence_stations"]] == [3, 4]
              and [s["x"] for s in ledger["slips"]["3"][1]["evidence_stations"]] == [6]
              and [s["x"] for s in ledger["slips"]["3"][2]["evidence_stations"]] == [10, 11, 12, 13])
        check("升档不产生新号（第三档没有新号条）",
              all(s["kind"] != "new" for s in ledger["slips"]["3"]))

        # 三档共同原位
        numbers = {entry["number"]: entry for entry in ledger["numbers"]}
        check("号1三档共同原位为 x3,4,6（x5=68 在高档掉队）",
              [s["x"] for s in numbers[1]["evidence"]["3"]] == [3, 4, 6]
              and numbers[1]["survives_three_tiers"])
        check("号2三档共同原位为 x10,11,12,13",
              [s["x"] for s in numbers[2]["evidence"]["3"]] == [10, 11, 12, 13]
              and numbers[2]["survives_three_tiers"])
        check("号3三档共同原位仅峰值 x18",
              [s["x"] for s in numbers[3]["evidence"]["3"]] == [18]
              and numbers[3]["survives_three_tiers"])
        check("号4只在第二档有据（降档点亮、升档消失），不能续过三档",
              not numbers[4]["survives_three_tiers"]
              and not numbers[4]["evidence"]["1"]
              and [s["x"] for s in numbers[4]["evidence"]["2"]] == [24]
              and not numbers[4]["evidence"]["3"])

        # 中档峰值归属
        peaks = {p["tier2_run_index"]: p for p in ledger["peak_readings"]}
        check("合纹峰值95落在号2三档原位 x11，但该段是合纹 -> 只记合纹读数、指出峰在x11",
              peaks[1]["kind"] == "merged"
              and peaks[1]["peak_luma"] == 95
              and [s["x"] for s in peaks[1]["peak_stations"]] == [11]
              and peaks[1]["numbers"] == [1, 2])
        check("独立纹峰值75在号3三档原位 x18 -> 号3个体读数",
              peaks[2]["kind"] == "individual" and peaks[2]["number"] == 3
              and peaks[2]["peak_luma"] == 75)
        check("号4 的中档纹只有一档证据 -> 峰值只能记合纹读数，不算到号4头上",
              peaks[3]["kind"] == "merged" and peaks[3]["numbers"] == [4]
              and peaks[3]["peak_luma"] == 48
              and [s["x"] for s in peaks[3]["peak_stations"]] == [24])

        # 重开可查
        slip = handoff.find_slip(ledger, ledger["slips"]["2"][0]["id"])
        check("按条号可查回签给谁", slip["origins"] == [1, 2] and slip["tier"] == 2)
        related = handoff.number_slips(ledger, 1)
        check("号1可查回涉及的全部条（中档合源条+高档两张具名条）",
              [s["id"] for s in related] == ["T2-S1", "T3-S1", "T3-S2"])
        check("号4 只留有一张新号条，绝不倒签到其他号",
              [s["id"] for s in handoff.number_slips(ledger, 4)] == ["T2-S3"]
              and handoff.number_slips(ledger, 4)[0]["kind"] == "new")

        # 门槛说明不涉及天体变亮
        check("账本注明只是检视门槛变化", "门槛" in ledger["threshold_note"])

        print("\n账本 JSON 摘要：")
        summary = {
            "thresholds": [r["threshold"] for r in ledger["reports"]],
            "tier1_numbers": ledger["tier1_numbers"],
            "slips_t2": [(s["kind_label"], s["origins"], s["number"])
                         for s in ledger["slips"]["2"]],
            "slips_t3": [(s["kind_label"], s["origins"], s["number"])
                         for s in ledger["slips"]["3"]],
            "peak_readings": [(p["kind_label"], p.get("number", p.get("numbers")),
                               p["peak_luma"], [s["x"] for s in p["peak_stations"]])
                              for p in ledger["peak_readings"]],
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))

        if failures:
            print(f"\n{len(failures)} 项失败：{failures}")
            sys.exit(1)
        print("\n全部规则验证通过。")


if __name__ == "__main__":
    main()
