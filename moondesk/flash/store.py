"""三闪移动单的本地存档：存单、回片与本次核签分开留存。"""

import json
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from threading import RLock
from uuid import uuid4

from PIL import Image

from ..frame import encode
from .cards import load_card


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def write_bytes(path, payload):
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_bytes(payload)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def write_document(path, data):
    write_bytes(path, json.dumps(data, ensure_ascii=False, indent=2).encode())


def read_document(path):
    if not path.is_file():
        raise FileNotFoundError(f"找不到移动单：{path}")
    return json.loads(path.read_text())


class FlashStore:
    """在存储根下维护 sheets/ 与 images/ 两个不可变目录。"""

    def __init__(self, root):
        self.root = Path(root)
        self.sheets_dir = self.root / "sheets"
        self.images_dir = self.root / "images"
        for directory in (self.sheets_dir, self.images_dir):
            directory.mkdir(parents=True, exist_ok=True)
        self.lock = RLock()

    @staticmethod
    def identifier(value):
        if not isinstance(value, str) or len(value) != 32 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError("移动单编号无效。")
        return value

    def sheet_path(self, sheet_id):
        return self.sheets_dir / f"{self.identifier(sheet_id)}.json"

    def list_sheets(self):
        entries = (read_document(path) for path in self.sheets_dir.glob("*.json"))
        return sorted(entries, key=lambda doc: (doc["updated"], doc["id"]), reverse=True)

    def get(self, sheet_id):
        return read_document(self.sheet_path(sheet_id))

    def save(self, document):
        sheet_id = document.setdefault("id", uuid4().hex)
        self.identifier(sheet_id)
        with self.lock:
            path = self.sheet_path(sheet_id)
            if path.exists():
                current = read_document(path)
                if current.get("revision") != document.get("revision"):
                    raise ValueError("移动单已被更新，请重新打开后再保存。")
                document["revision"] = current["revision"] + 1
            else:
                document.setdefault("revision", 1)
            document["updated"] = stamp()
            write_document(path, document)
        return document

    def add_image(self, image, role):
        if isinstance(image, Image.Image):
            payload = encode(image)
        else:
            payload = bytes(image)
        digest = sha256(payload).hexdigest()
        path = self.images_dir / f"{digest}.png"
        if not path.exists():
            write_bytes(path, payload)
        with Image.open(path) as check:
            width, height = check.size
        return {"hash": digest, "role": role, "width": width, "height": height}

    def image_path(self, digest):
        path = self.images_dir / f"{digest}.png"
        if not path.exists():
            raise FileNotFoundError("找不到该原照。")
        return path

    def create_sheet(self, title, card_overrides=None):
        card = load_card(card_overrides)
        document = {
            "id": uuid4().hex,
            "title": title,
            "created": stamp(),
            "updated": stamp(),
            "revision": 1,
            "card": card,
            "stage": "created",
            # 存单：工卡、规划、原照哈希、两枚原点的读数与真实采用的步向量承诺。
            "plan": None,
            "images": {},
            "measurements": {},
            "adopted_vector": None,
            "commitment": None,
            # 回片：另一次普通导入的同格回照。
            "recheck": None,
            # 本次核签：相容向量枚举与签收结论。
            "verification": None,
        }
        return self.save(document)
