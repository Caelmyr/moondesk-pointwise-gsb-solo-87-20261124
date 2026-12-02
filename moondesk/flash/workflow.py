"""三闪移动单工作流：规划、保存检查、回照导入与核签。"""

from pathlib import Path

import numpy as np
from PIL import Image

from ..frame import decode
from . import imaging, planning, statistics
from .cards import step_matrix
from .store import FlashStore

#: 核签结论枚举。
OUTCOMES = {
    "signed": "签收：实证齐且所有相容移动兑现原单",
    "returned": "退回：找不到整张共用的相容移动，或有合法移动但全不兑现承诺",
    "pending": "待补：证据有缺，或能兑现与不能兑现的相容移动并存",
}


class FlashWorkflow:
    def __init__(self, root):
        self.store = FlashStore(root)

    # ---------- 建单与规划 ----------
    def create(self, title, card_overrides=None, preferred="horizontal"):
        sheet = self.store.create_sheet(title, card_overrides)
        return self.plan(sheet["id"], preferred)

    def plan(self, sheet_id, preferred="horizontal"):
        sheet = self.store.get(sheet_id)
        plan = planning.plan_motion(sheet["card"], preferred)
        sheet["plan"] = plan
        sheet["stage"] = "planned"
        return self.store.save(sheet)

    # ---------- 拍摄（教学合成） ----------
    def shoot(self, sheet_id, actual_vector=None, scene_seed=20261202,
              static_seed=11, flash_seed=22, recheck_seed=33,
              noise_sigma=imaging.DEFAULT_NOISE, flash_boost=0.0):
        """生成静置原照与三闪同片原照并保存检查。"""
        sheet = self.store.get(sheet_id)
        card = sheet["card"]
        if actual_vector is None:
            actual_vector = sheet["plan"]["chosen"]["vector"]
        actual_vector = [float(actual_vector[0]), float(actual_vector[1])]
        scene = imaging.build_scene(card, seed=scene_seed)
        static_rgb = imaging.render_static(card, scene, noise_sigma=noise_sigma, seed=static_seed)
        flash_rgb = imaging.render_flash(card, scene, actual_vector, noise_sigma=noise_sigma,
                                         seed=flash_seed, spot_boost=flash_boost)
        static_meta = self.store.add_image(imaging.to_pil(static_rgb), "static")
        flash_meta = self.store.add_image(imaging.to_pil(flash_rgb), "flash")
        sheet["images"] = {"static": static_meta, "flash": flash_meta}
        sheet["scene_seed"] = scene_seed
        return self._save_inspection(sheet, static_rgb, flash_rgb, actual_vector)

    def import_photos(self, sheet_id, static_path, flash_path, actual_vector):
        """用外部导入的两张原照保存检查（路径不在受信脚本目录内执行）。"""
        sheet = self.store.get(sheet_id)
        with open(static_path, "rb") as handle:
            static_rgb = np.array(decode(handle.read()))
        with open(flash_path, "rb") as handle:
            flash_rgb = np.array(decode(handle.read()))
        card = sheet["card"]
        for name, rgb in (("static", static_rgb), ("flash", flash_rgb)):
            if rgb.shape[0] != card["height"] or rgb.shape[1] != card["width"]:
                raise ValueError(f"{name} 原照尺寸与教学卡 {card['width']}×{card['height']} 不符。")
        sheet["images"] = {
            "static": self.store.add_image(Image.fromarray(static_rgb), "static"),
            "flash": self.store.add_image(Image.fromarray(flash_rgb), "flash"),
        }
        return self._save_inspection(sheet, static_rgb, flash_rgb,
                                     [float(actual_vector[0]), float(actual_vector[1])])

    def _save_inspection(self, sheet, static_rgb, flash_rgb, actual_vector):
        """保存检查：原照、两枚原点读数/剖线/散布、真实步向量与承诺。"""
        card = sheet["card"]
        static_stats = statistics.measure_photo(static_rgb, card)
        flash_stats = statistics.measure_photo(flash_rgb, card)
        diffs = statistics.all_diffs(static_stats, flash_stats)
        matrix = step_matrix(card, actual_vector)
        length = float(np.hypot(*actual_vector))
        commitment = planning._direction_pass(card, actual_vector)
        commitment["promise"] = sheet["plan"]["promise"]
        commitment["step_length_ok"] = abs(length - card["step_length"]) <= 1e-9
        sheet.update(
            stage="inspected",
            measurements={"static": static_stats, "flash": flash_stats, "diffs": diffs},
            adopted_vector=[round(actual_vector[0], 5), round(actual_vector[1], 5)],
            commitment=commitment,
        )
        return self.store.save(sheet)

    # ---------- 回片 ----------
    def recheck_synthetic(self, sheet_id, vector=None, seed=44,
                          noise_sigma=imaging.DEFAULT_NOISE,
                          scene_seed=None, flash_boost=0.0):
        """另一次同格回照：独立噪声、同一次实际直线移动。"""
        sheet = self.store.get(sheet_id)
        if vector is None:
            vector = sheet["adopted_vector"]
        if vector is None:
            raise ValueError("请先保存检查并确认真实采用的步向量。")
        seed_card = sheet["card"]
        scene = imaging.build_scene(seed_card, seed=scene_seed or sheet.get("scene_seed", 20261202))
        rgb = imaging.render_flash(seed_card, scene, vector, noise_sigma=noise_sigma,
                                   seed=seed, spot_boost=flash_boost)
        return self.import_recheck(sheet_id, rgb, note="合成同格回照（独立噪声）")

    def import_recheck(self, sheet_id, rgb_or_path, note="普通导入的同格回照"):
        sheet = self.store.get(sheet_id)
        if isinstance(rgb_or_path, (str, Path)):
            with open(rgb_or_path, "rb") as handle:
                rgb = np.array(decode(handle.read()))
            image = Image.fromarray(rgb)
        elif isinstance(rgb_or_path, Image.Image):
            image = rgb_or_path.convert("RGB")
            rgb = np.array(image)
        else:
            rgb = np.asarray(rgb_or_path)
            image = Image.fromarray(rgb)
        card = sheet["card"]
        if rgb.shape[0] != card["height"] or rgb.shape[1] != card["width"]:
            raise ValueError(f"回照尺寸与教学卡 {card['width']}×{card['height']} 不符。")
        meta = self.store.add_image(image, "recheck")
        stats = statistics.measure_photo(rgb, card)
        sheet["recheck"] = {
            "image": meta, "note": note, "measurement": stats,
            "diffs_to_static": statistics.all_diffs(sheet["measurements"]["static"], stats),
        }
        sheet["stage"] = "rechecked"
        return self.store.save(sheet)

    # ---------- 核签 ----------
    def verify(self, sheet_id, angle_step_deg=0.02):
        sheet = self.store.get(sheet_id)
        card = sheet["card"]
        recheck = sheet.get("recheck")
        result = {
            "outcome": None,
            "reasons": [],
            "compatible_vectors": [],
            "compatible_clusters": [],
            "per_spot_angles": [],
            "best_fit": None,
            "common_intersection": False,
            "all_honor_commitment": None,
            "honor_details": [],
        }
        if recheck is None:
            result["outcome"] = "pending"
            result["reasons"].append("缺少同格回照，证据不足。")
            sheet["verification"] = result
            sheet["stage"] = "pending"
            return self.store.save(sheet)

        diffs = recheck["diffs_to_static"]
        if any(diff is None for diff in diffs):
            missing = [index for index, diff in enumerate(diffs) if diff is None]
            result["outcome"] = "pending"
            result["reasons"].append(f"光点 {missing} 留缺（剪切、窗未拍全或净光不可用），证据有缺。")
            sheet["verification"] = result
            sheet["stage"] = "pending"
            return self.store.save(sheet)

        accepted, per_spot, clusters = statistics.compatible_vectors(card, diffs, angle_step_deg)
        result["compatible_clusters"] = clusters
        result["per_spot_angles"] = [
            {"spot_index": index,
             "explainable": len(angles) > 0,
             "clusters_deg": statistics._angle_clusters(angles, angle_step_deg)}
            for index, angles in enumerate(per_spot)
        ]
        result["best_fit"] = statistics.best_fit_vector(card, diffs)

        separately = all(any(angles) for angles in per_spot)
        if not accepted:
            result["outcome"] = "returned"
            if separately:
                result["reasons"].append("两枚光点各自能找到解释方向，但没有一份整张共用的步向量。")
            else:
                result["reasons"].append("工卡步长与容差内找不到相容的共用步向量。")
            sheet["verification"] = result
            sheet["stage"] = "returned"
            return self.store.save(sheet)

        result["common_intersection"] = True
        result["compatible_vectors"] = accepted
        promise = sheet["commitment"]["promise"]
        honor_rows = []
        honored = 0
        for candidate in accepted:
            holds = planning.promise_holds(card, candidate["vector"], promise)
            honor_rows.append({
                "theta_deg": candidate["theta_deg"], "vector": candidate["vector"],
                "honors_commitment": holds,
            })
            honored += int(holds)
        result["honor_details"] = honor_rows
        result["all_honor_commitment"] = honored == len(accepted)

        if honored == 0:
            result["outcome"] = "returned"
            result["reasons"].append("存在合法实际移动，但全部相容移动都不兑现已签清晰度承诺。")
            sheet["stage"] = "returned"
        elif honored == len(accepted):
            result["outcome"] = "signed"
            result["reasons"].append("实证齐，且所有相容移动均兑现原单承诺。")
            sheet["stage"] = "signed"
        else:
            result["outcome"] = "pending"
            result["reasons"].append("相容移动中能兑现与不能兑现承诺的情况并存，先待补证据。")
            sheet["stage"] = "pending"
        sheet["verification"] = result
        return self.store.save(sheet)

    def get(self, sheet_id):
        return self.store.get(sheet_id)

    def list_sheets(self):
        return self.store.list_sheets()

    def image_bytes(self, sheet_id, role):
        sheet = self.store.get(sheet_id)
        if role in ("static", "flash"):
            digest = sheet["images"][role]["hash"]
        elif role == "recheck":
            digest = sheet["recheck"]["image"]["hash"]
        else:
            raise ValueError("未知原照角色。")
        return self.store.image_path(digest).read_bytes()
