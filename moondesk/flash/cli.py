"""三闪移动单命令行：建单 / 规划 / 拍摄 / 回片 / 核签 / 查阅。"""

import argparse
import json
import sys

from .workflow import FlashWorkflow, OUTCOMES


def _print(document):
    json.dump(document, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


def build_parser():
    parser = argparse.ArgumentParser(prog="python -m moondesk.flash",
                                     description="MoonDesk 三闪移动单工作台")
    parser.add_argument("--root", default="runtime-data/flash", help="存档根目录")
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create", help="新建移动单并装台规划")
    create.add_argument("title")
    create.add_argument("--prefer", choices=("horizontal", "vertical"), default="horizontal")

    plan = sub.add_parser("plan", help="重新规划步向量")
    plan.add_argument("sheet_id")
    plan.add_argument("--prefer", choices=("horizontal", "vertical"), default="horizontal")

    shoot = sub.add_parser("shoot", help="合成静置原照与三闪原照并保存检查")
    shoot.add_argument("sheet_id")
    shoot.add_argument("--vx", type=float)
    shoot.add_argument("--vy", type=float)
    shoot.add_argument("--flash-boost", type=float, default=0.0, help="额外抬高光点亮度（制造剪切）")
    shoot.add_argument("--noise", type=float, default=0.03)

    import_photos = sub.add_parser("import-photos", help="导入外部静置/三闪原照")
    import_photos.add_argument("sheet_id")
    import_photos.add_argument("--static", required=True)
    import_photos.add_argument("--flash", required=True)
    import_photos.add_argument("--vx", type=float, required=True)
    import_photos.add_argument("--vy", type=float, required=True)

    recheck = sub.add_parser("recheck", help="合成或导入另一次同格回照")
    recheck.add_argument("sheet_id")
    recheck.add_argument("--image", help="导入回照 PNG；缺省为合成回照")
    recheck.add_argument("--vx", type=float)
    recheck.add_argument("--vy", type=float)
    recheck.add_argument("--flash-boost", type=float, default=0.0)
    recheck.add_argument("--noise", type=float, default=0.03)

    verify = sub.add_parser("verify", help="枚举相容共用步向量并核签")
    verify.add_argument("sheet_id")
    verify.add_argument("--angle-step", type=float, default=0.02)

    sub.add_parser("list", help="列出全部移动单")
    show = sub.add_parser("show", help="查看移动单完整存单")
    show.add_argument("sheet_id")

    export = sub.add_parser("export-image", help="导出原照 PNG")
    export.add_argument("sheet_id")
    export.add_argument("role", choices=("static", "flash", "recheck"))
    export.add_argument("output")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    workflow = FlashWorkflow(args.root)

    if args.command == "create":
        _print(workflow.create(args.title, preferred=args.prefer))
        return 0
    if args.command == "list":
        _print(workflow.list_sheets())
        return 0

    if args.command == "plan":
        _print(workflow.plan(args.sheet_id, args.prefer))
        return 0
    if args.command == "shoot":
        vector = [args.vx, args.vy] if args.vx is not None and args.vy is not None else None
        sheet = workflow.shoot(args.sheet_id, actual_vector=vector,
                               noise_sigma=args.noise, flash_boost=args.flash_boost)
        _print(sheet)
        return 0
    if args.command == "import-photos":
        sheet = workflow.import_photos(args.sheet_id, args.static, args.flash,
                                       (args.vx, args.vy))
        _print(sheet)
        return 0
    if args.command == "recheck":
        if args.image:
            sheet = workflow.import_recheck(args.sheet_id, args.image)
        else:
            vector = [args.vx, args.vy] if args.vx is not None and args.vy is not None else None
            sheet = workflow.recheck_synthetic(args.sheet_id, vector=vector,
                                               noise_sigma=args.noise, flash_boost=args.flash_boost)
        _print(sheet)
        return 0
    if args.command == "verify":
        sheet = workflow.verify(args.sheet_id, args.angle_step)
        verification = sheet["verification"]
        _print(sheet)
        print(f"核签结论：{verification['outcome']} — {OUTCOMES[verification['outcome']]}",
              file=sys.stderr)
        return 0
    if args.command == "show":
        _print(workflow.get(args.sheet_id))
        return 0
    if args.command == "export-image":
        from pathlib import Path
        Path(args.output).write_bytes(workflow.image_bytes(args.sheet_id, args.role))
        print(f"已导出 {args.role} 原照到 {args.output}")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
