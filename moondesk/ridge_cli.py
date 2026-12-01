"""剖线工单命令行：开卡、求解、开复查工单、收回片，结果写入原报告目录。

用法（``--data`` 为全局参数，放在子命令前）::

    python -m moondesk.ridge_cli [--data runtime-data/ridge] open 工卡.json
    python -m moondesk.ridge_cli [--data ...] solve <case_id>
    python -m moondesk.ridge_cli [--data ...] recheck <case_id>
    python -m moondesk.ridge_cli [--data ...] return <case_id> 回片.json
    python -m moondesk.ridge_cli [--data ...] demo
    python -m moondesk.ridge_cli [--data ...] list
"""

import argparse
import json
import os
from pathlib import Path

from . import ridge
from .ridge_book import InvalidState, RidgeBook

try:
    from image_lab.validation import Invalid
except ModuleNotFoundError:  # pragma: no cover - 与 ridge.py 同一离线兜底
    class Invalid(ValueError):
        pass


def default_root():
    return Path(os.environ.get("MOONDESK_DATA", "runtime-data")) / "ridge"


def load_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def print_json(payload):
    print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False))


def summarize_solution(solution):
    if not solution["feasible"]:
        contradiction = solution["contradictions"][0]
        print(f"结论：无共用剖线（{contradiction['kind']} 矛盾）")
        print(contradiction["message"])
        for gap in contradiction["stations"]:
            print(f"  - {gap['id']}：西灯允许 {gap['west_range']} / 东灯允许 {gap['east_range']}")
        return
    print(f"结论：{solution['profile_count']} 条共用剖线同时解释两张照片")
    for row in solution["joint_stations"]:
        if row["fixed"] is not None:
            print(f"  - {row['id']} 定高 {row['fixed']} 格")
        else:
            print(f"  - {row['id']} 待定，允许 {row['allowed']}")
    if solution["profile_count"] <= 12:
        for profile in solution["profiles"]:
            print("    " + " ".join(f"{k}={v}" for k, v in profile.items()))


def main(argv=None):
    parser = argparse.ArgumentParser(description="月坑直剖线双灯工单台")
    parser.add_argument("--data", type=Path, default=default_root(), help="原报告目录")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("demo", help="用内置样例工卡走完整流程")
    opener = sub.add_parser("open", help="登记一张工卡并求双灯共用剖线")
    opener.add_argument("workcard")
    solver = sub.add_parser("solve", help="复查某工单当前解")
    solver.add_argument("case_id")
    recheck = sub.add_parser("recheck", help="决定并开出唯一一次复查实拍工单")
    recheck.add_argument("case_id")
    ret = sub.add_parser("return", help="按随片记录核验回片并归档")
    ret.add_argument("case_id")
    ret.add_argument("return_film")
    lister = sub.add_parser("list", help="列出全部工单")
    lister.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    book = RidgeBook(args.data)
    try:
        return run(args, book)
    except Invalid as exc:
        parser.exit(2, f"工卡不合规：{exc}\n")
    except InvalidState as exc:
        parser.exit(2, f"工单状态不允许：{exc}\n")


def run(args, book):
    if args.command == "demo":
        record = book.open_case(ridge.SAMPLE_CARD)
        print(f"样例工单 {record['case_id']} 已登记")
        summarize_solution(record["solution"])
        record = book.issue_recheck(record["case_id"])
        decision = record["plan"]["decision"]
        print("\n复查取舍：", "整槽高角东灯" if decision["chosen"] == "full" else "中部窄窗低角东灯")
        print(decision["rule"])
        for item in decision["not_guaranteed"]:
            print("  无法保证：" + item)
        print_json({"plan": record["plan"]})
        return 0

    if args.command == "open":
        record = book.open_case(load_json(args.workcard))
        print(f"工单 {record['case_id']} 已登记到 {args.data}")
        summarize_solution(record["solution"])
        print_json({"case_id": record["case_id"], "solution": record["solution"]})
        return 0

    if args.command == "list":
        entries = book.list_cases()
        if args.json:
            print_json(entries)
        else:
            for entry in entries:
                print(entry["case_id"], entry["title"],
                      "feasible" if entry["solution"]["feasible"] else "contradiction")
        return 0

    record = book.case(args.case_id)

    if args.command == "solve":
        summarize_solution(record["solution"])
        print_json(record["solution"])
        return 0

    if args.command == "recheck":
        updated = book.issue_recheck(args.case_id)
        decision = updated["plan"]["decision"]
        print("复查取舍：", "整槽高角东灯" if decision["chosen"] == "full" else "中部窄窗低角东灯")
        print(decision["rule"])
        for item in decision["guaranteed"]:
            print("  保住：" + item)
        for item in decision["not_guaranteed"]:
            print("  无法保证：" + item)
        print_json(updated["plan"])
        return 0

    if args.command == "return":
        _, entry = book.accept_return(args.case_id, load_json(args.return_film))
        print(entry["verdict"]["message"])
        print_json(entry["verdict"])
        return 0

    parser.error("未知命令")  # pragma: no cover


if __name__ == "__main__":
    raise SystemExit(main())
