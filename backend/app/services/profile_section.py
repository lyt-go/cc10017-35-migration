"""剖面图编绘领域服务

剖面提交审核必须关联坐标转换凭据，并核对两端参考版本；状态流转仍由服务层完成。
"""
from __future__ import annotations

from typing import Any

from app.services import coordinate_reference as coords
from app.services.base import BaseModuleService


class ProfileSectionService(BaseModuleService):
    MODULE = "profile_section"
    ENTITY = "剖面资料"
    LIST_FIELDS = ["剖面编号", "所属项目", "剖面起点", "剖面终点", "起点测点", "终点测点", "水平比例尺", "垂直比例尺", "编绘人", "备注说明"]
    REQUIRED_FIELDS = ["剖面编号", "所属项目", "剖面起点"]
    STATUS_ORDER = ["待编绘", "编绘中", "已提交", "已审核"]
    ACTION_RULES = {"开始编绘": "编绘中", "提交剖面": "已提交", "审核通过": "已审核"}
    NEGATIVE_ACTIONS = []

    def run_action(
        self, entry_id: int, action: str, payload: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if action != "提交剖面":
            return super().run_action(entry_id, action, payload)
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        credential_id = str((payload or {}).get("credential_id") or "").strip() or None
        try:
            result = coords.submit_review(entry, credential_id=credential_id)
        except coords.CoordinateReferenceError as exc:
            return None, str(exc)
        if not result["ok"]:
            return None, result["message"]
        return entry, result["message"]
