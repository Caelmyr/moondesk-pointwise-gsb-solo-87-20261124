"""三闪移动单的 HTTP 接口。

存单（规划/拍摄/保存检查）、回片（普通导入或合成同格回照）与本次核签在
URL 与存档字段上都分开；原照以 PNG 提供，复用 MoonDesk 的错误约定。
"""

from io import BytesIO
from pathlib import Path

from flask import Blueprint, jsonify, render_template, request, send_file

from image_lab.validation import Invalid

from ..frame import decode
from .workflow import FlashWorkflow, OUTCOMES


def _body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise Invalid("请提交 JSON 对象。")
    return data


def install(app, root):
    workflow = FlashWorkflow(root)
    blueprint = Blueprint("flash", __name__, url_prefix="/flash")

    @app.errorhandler(ValueError)
    def value_error(error):
        return jsonify({"error": str(error), "type": "invalid"}), 400

    @app.errorhandler(FileNotFoundError)
    def missing_error(error):
        return jsonify({"error": str(error), "type": "not_found"}), 404

    @app.get("/flash-desk")
    def desk():
        return render_template("flash.html")

    @blueprint.get("/health")
    def health():
        return jsonify(status="ready", service="moondesk-flash", outcomes=OUTCOMES)

    @blueprint.get("/sheets")
    def list_sheets():
        return jsonify(workflow.list_sheets())

    @blueprint.post("/sheets")
    def create_sheet():
        body = _body()
        title = str(body.get("title") or "三闪移动单").strip()[:160] or "三闪移动单"
        prefer = body.get("prefer", "horizontal")
        if prefer not in ("horizontal", "vertical"):
            raise Invalid("方向偏好须为 horizontal 或 vertical。")
        return jsonify(workflow.create(title, preferred=prefer)), 201

    @blueprint.get("/sheets/<sheet_id>")
    def get_sheet(sheet_id):
        return jsonify(workflow.get(sheet_id))

    @blueprint.post("/sheets/<sheet_id>/plan")
    def replan(sheet_id):
        body = _body()
        prefer = body.get("prefer", "horizontal")
        if prefer not in ("horizontal", "vertical"):
            raise Invalid("方向偏好须为 horizontal 或 vertical。")
        return jsonify(workflow.plan(sheet_id, prefer))

    @blueprint.post("/sheets/<sheet_id>/shoot")
    def shoot(sheet_id):
        body = _body()
        vector = body.get("vector")
        if vector is not None:
            if not isinstance(vector, (list, tuple)) or len(vector) != 2:
                raise Invalid("步向量须是 [vx, vy]。")
            vector = [float(vector[0]), float(vector[1])]
        sheet = workflow.shoot(
            sheet_id, actual_vector=vector,
            noise_sigma=float(body.get("noise", 0.03)),
            flash_boost=float(body.get("flash_boost", 0.0)))
        return jsonify(sheet)

    @blueprint.post("/sheets/<sheet_id>/recheck/synthetic")
    def recheck_synthetic(sheet_id):
        body = _body()
        vector = body.get("vector")
        if vector is not None:
            if not isinstance(vector, (list, tuple)) or len(vector) != 2:
                raise Invalid("步向量须是 [vx, vy]。")
            vector = [float(vector[0]), float(vector[1])]
        sheet = workflow.recheck_synthetic(
            sheet_id, vector=vector,
            noise_sigma=float(body.get("noise", 0.03)),
            flash_boost=float(body.get("flash_boost", 0.0)))
        return jsonify(sheet)

    @blueprint.post("/sheets/<sheet_id>/recheck/import")
    def recheck_import(sheet_id):
        file = request.files.get("recheck")
        if not file or not file.filename:
            raise Invalid("请选择同格回照 PNG。")
        rgb = decode(file.stream.read())
        sheet = workflow.import_recheck(sheet_id, rgb,
                                        note=f"导入回照：{Path(file.filename).name}")
        return jsonify(sheet)

    @blueprint.post("/sheets/<sheet_id>/verify")
    def verify(sheet_id):
        body = _body()
        step = float(body.get("angle_step", 0.02))
        if not 0.001 <= step <= 1.0:
            raise Invalid("角度步长须在 0.001 至 1 度之间。")
        return jsonify(workflow.verify(sheet_id, step))

    @blueprint.get("/sheets/<sheet_id>/image/<role>.png")
    def sheet_image(sheet_id, role):
        if role not in ("static", "flash", "recheck"):
            raise Invalid("未知原照角色。")
        payload = workflow.image_bytes(sheet_id, role)
        return send_file(BytesIO(payload), mimetype="image/png", max_age=0)

    app.register_blueprint(blueprint)
