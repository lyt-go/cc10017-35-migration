"""坐标参考迁移与剖面交审接口。

与通用资源路由分开注册，并排在资源路由之前，避免 ``/api/{module}`` 抢占
``/api/coordinate-reference/...`` 这组固定路径。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services import coordinate_reference as coords

router = APIRouter(prefix="/api/coordinate-reference", tags=["坐标参考"])


class MigratePayload(BaseModel):
    point_refs: list[str] | None = None
    project_id: str = ""
    target_reference: str = coords.DEFAULT_TARGET_REFERENCE
    credential_id: str = coords.DEFAULT_CREDENTIAL
    note: str = ""


class CorrectionPayload(BaseModel):
    x: Any = ""
    y: Any = ""
    elevation: Any = ""
    source_reference: str = ""
    credential_id: str | None = None
    note: str = ""


class ReviewPayload(BaseModel):
    credential_id: str | None = None
    remark: str = ""


class HandoverPayload(BaseModel):
    reason: str = ""
    attach_old_records: bool = True


def _guard(call):
    try:
        return call()
    except coords.CoordinateReferenceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/references")
def list_references() -> dict[str, Any]:
    return coords.list_references()


@router.post("/migrate")
def migrate(payload: MigratePayload) -> dict[str, Any]:
    return _guard(lambda: coords.migrate(
        payload.point_refs,
        target_reference=payload.target_reference,
        credential_id=payload.credential_id,
        project_id=payload.project_id,
        note=payload.note,
    ))


@router.get("/points/{point_ref}")
def point_snapshot(point_ref: str) -> dict[str, Any]:
    return _guard(lambda: coords.point_snapshot(point_ref))


@router.get("/points/{point_ref}/history")
def point_history(point_ref: str) -> dict[str, Any]:
    return _guard(lambda: coords.history(point_ref))


@router.post("/points/{point_ref}/corrections")
def record_correction(point_ref: str, payload: CorrectionPayload) -> dict[str, Any]:
    return _guard(lambda: coords.record_correction(
        point_ref,
        x=payload.x,
        y=payload.y,
        elevation=payload.elevation,
        source_reference=payload.source_reference,
        credential_id=payload.credential_id,
        note=payload.note,
    ))


@router.get("/profiles/{profile_ref}/trace")
def profile_trace(profile_ref: str) -> dict[str, Any]:
    return _guard(lambda: coords.coordinate_trace(profile_ref))


@router.get("/profiles/{profile_ref}/receipt")
def profile_receipt(profile_ref: str) -> dict[str, Any]:
    receipt = _guard(lambda: coords.review_receipt(profile_ref))
    if receipt is None:
        raise HTTPException(status_code=404, detail="该剖面尚无交审回执")
    return receipt


@router.post("/profiles/{profile_ref}/submit-review")
def submit_review(profile_ref: str, payload: ReviewPayload) -> dict[str, Any]:
    return _guard(lambda: coords.submit_review(
        profile_ref,
        credential_id=payload.credential_id,
        remark=payload.remark,
    ))


@router.post("/profiles/{profile_ref}/handover")
def handover(profile_ref: str, payload: HandoverPayload) -> dict[str, Any]:
    return _guard(lambda: coords.handover(
        profile_ref,
        reason=payload.reason,
        attach_old_records=payload.attach_old_records,
    ))
