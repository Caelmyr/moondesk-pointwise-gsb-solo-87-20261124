"""剖线工单原报告的本地存档：工卡、求解结论、复查取舍与回片核验不可变留痕。"""

from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from uuid import uuid4

from werkzeug.exceptions import NotFound

from . import ridge
from .store import read_document, write_document


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class InvalidState(ValueError):
    pass


class RidgeBook:
    """每件月坑模型一个工单目录，回片追加、原证只读。"""

    def __init__(self, root):
        self.root = Path(root)
        self.cards = self.root / "cards"
        for directory in (self.cards,):
            directory.mkdir(parents=True, exist_ok=True)
        self.lock = RLock()

    @staticmethod
    def _case_id(value):
        if not isinstance(value, str) or len(value) != 32 or any(c not in "0123456789abcdef" for c in value):
            raise NotFound("找不到该剖线工单。")
        return value

    def list_cases(self):
        entries = (read_document(path) for path in self.cards.glob("*.json"))
        return sorted(entries, key=lambda record: (record["created"], record["case_id"]), reverse=True)

    def case_path(self, case_id):
        return self.cards / f"{self._case_id(case_id)}.json"

    def case(self, case_id):
        return read_document(self.case_path(case_id))

    def open_case(self, payload):
        card = ridge.parse_workcard(payload)
        solution = ridge.solve(card)
        record = {
            "case_id": uuid4().hex,
            "title": card["title"],
            "created": stamp(),
            "revision": 1,
            "card": card,
            "solution": solution,
            "extra_evidence": [],
            "plan": None,
            "returns": [],
        }
        with self.lock:
            write_document(self.case_path(record["case_id"]), record)
        return record

    def issue_recheck(self, case_id):
        """按两种前台组合的分辨力决定本次实拍窗口，并把取舍写进原报告。"""
        with self.lock:
            record = self.case(case_id)
            if record["plan"] is not None:
                raise InvalidState("该工单已开过复查工单，拆台前只准再实拍一次。")
            plan = ridge.plan_recheck(record["card"], record["solution"])
            record["plan"] = {
                "plan_id": uuid4().hex,
                "issued": stamp(),
                "decision": plan["decision"],
                "options": plan["options"],
                "status": "awaiting_return",
            }
            record["revision"] += 1
            write_document(self.case_path(record["case_id"]), record)
        return record

    def accept_return(self, case_id, payload):
        """核回片随片记录；只有灯位站位全合且确有缩解时才让回片消耗原证。"""
        with self.lock:
            record = self.case(case_id)
            if record["plan"] is None:
                raise InvalidState("尚未开复查工单，没有可回片的组合。")
            if record["plan"]["status"] != "awaiting_return":
                raise InvalidState("实拍窗口已用过，本夹位不能再收第二份原照。")
            plan_view = {"decision": record["plan"]["decision"],
                         "options": record["plan"]["options"]}
            verdict = ridge.verify_return(record["card"], record["solution"],
                                          plan_view, payload)
            entry = {"return_id": uuid4().hex, "received": stamp(),
                     "payload": deepcopy(payload), "verdict": verdict}
            record["returns"].append(entry)
            # 灯位/站位不合的回片不消耗实拍窗口：留痕但工单仍待回片。
            if verdict["status"] == "rejected":
                record["revision"] += 1
                write_document(self.case_path(record["case_id"]), record)
                return record, entry
            record["plan"]["status"] = "closed"
            # 仅合证且真正缩解/定形时，把该次观察折成额外证据重算原解；
            # 冲突或无缩解一律保留原证结论。
            if verdict["consumed"] and verdict["status"] in ("fixed", "narrowed"):
                chosen = record["plan"]["decision"]["chosen"]
                # 直接采用核验阶段归一化后的亮/影记号，别名不进入重解约束。
                extra = {
                    "rise": record["plan"]["options"][chosen]["rise"],
                    "observations": dict(verdict["normalized_observations"]),
                }
                record["extra_evidence"].append(extra)
                merged_extra = _merge_evidence(record["extra_evidence"])
                record["solution"] = ridge.solve(record["card"], merged_extra)
                record["solution"]["evidence_note"] = verdict["message"]
            record["revision"] += 1
            write_document(self.case_path(record["case_id"]), record)
            return record, entry


def _merge_evidence(evidence):
    """多次合证回片合并为同一额外约束（本流程实拍窗口只允许一次，仍做防御合并）。"""
    if not evidence:
        return None
    rise = evidence[0]["rise"]
    observations = {}
    for piece in evidence:
        if piece["rise"] != rise:
            raise InvalidState("不同灯位的回片不能合并为同一影线约束。")
        observations.update(piece["observations"])
    return {"rise": rise, "observations": observations}
