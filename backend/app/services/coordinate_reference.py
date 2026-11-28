"""坐标参考迁移：把裸坐标登记为可追溯的参考版本，并给剖面交审提供凭据核验。

设计约束：
- ``survey_point`` 行上的 ``坐标X(m)`` / ``坐标Y(m)`` 是旧坐标读取入口，迁移不覆盖；
- 每个测点另有一套带参考版本的坐标记录，迁移结果单独落一条记录；
- 迁移必须带转换凭据，凭据绑定源参考、目标参考和 X/Y 平移规则；
- 同一测点目标参考已有生效记录时一律跳过，迁移重试不会二次套用变换；
- 来源待确认的现场更正只落“待核”记录，原数值保留，不生成新参考版本；
- 剖面交审同时核对两端参考版本，只有同一显式参考才能通过。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.store import store

LEGACY_REFERENCE = "LOCAL-RAW"
DEFAULT_TARGET_REFERENCE = "LOCAL-V1"
UNKNOWN_REFERENCE = "待确认"

STATUS_EFFECTIVE = "生效"
STATUS_PENDING = "待核"
STATUS_SUPERSEDED = "已替换"

_UNKNOWN_SOURCE_TOKENS = {
    "", "unknown", "unconfirmed", "none", "null", "待确认", "待核",
    "不明", "来源不明", "未知", "来源未知",
}

_DEFAULT_CREDENTIAL = "CRED-LOCAL-V1-001"
DEFAULT_CREDENTIAL = _DEFAULT_CREDENTIAL


class CoordinateReferenceError(ValueError):
    """坐标迁移或交审核验的输入/状态不满足业务规则。"""


# ---------------------------------------------------------------------------
# 内存账本
# ---------------------------------------------------------------------------

class CoordinateLedger:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.references: dict[str, dict[str, Any]] = {
            LEGACY_REFERENCE: {
                "code": LEGACY_REFERENCE,
                "name": "历史裸坐标（未声明参考版本）",
                "explicit": False,
                "status": "历史版本",
                "description": "旧坐标读取方式保留，可作迁移源，也可作为已校核旧点续办依据。",
            },
            DEFAULT_TARGET_REFERENCE: {
                "code": DEFAULT_TARGET_REFERENCE,
                "name": "本地工程坐标系 V1",
                "explicit": True,
                "status": "启用",
                "description": "为剖面测点补充的显式本地坐标参考版本。",
            },
        }
        self.credentials: dict[str, dict[str, Any]] = {
            _DEFAULT_CREDENTIAL: {
                "凭据编号": _DEFAULT_CREDENTIAL,
                "名称": "历史裸坐标 → 本地工程坐标系 V1",
                "源参考": LEGACY_REFERENCE,
                "目标参考": DEFAULT_TARGET_REFERENCE,
                "转换规则": {
                    "dx": 100.0,
                    "dy": -50.0,
                    "单位": "m",
                    "公式": "X' = X + 100; Y' = Y - 50",
                },
            },
        }
        self.records: list[dict[str, Any]] = []
        self.migration_runs: list[dict[str, Any]] = []
        self.receipts: list[dict[str, Any]] = []
        self.handovers: list[dict[str, Any]] = []
        self._seq = 0
        self._seed_partial_migration()

    def next_id(self) -> int:
        self._seq += 1
        return self._seq

    def _seed_partial_migration(self) -> None:
        """初始数据：CP-A1 已完成迁移（上一轮中断留下的生效记录）。

        这条记录模拟“迁移中断后重试”的现场：重试时必须识别它已经转换过，
        不能再次套用 X+100 / Y-50。
        """
        point = _find_point("CP-A1")
        if point is None:
            return
        run = {
            "id": self.next_id(),
            "状态": "中断",
            "目标参考": DEFAULT_TARGET_REFERENCE,
            "凭据编号": _DEFAULT_CREDENTIAL,
            "创建时间": _now(),
            "说明": "上一轮迁移在 CP-A1 落库后中断",
            "结果": [{
                "point_id": int(point.get("id", 0)),
                "point_code": str(point.get("测点编号", "")),
                "action": "converted",
                "reference": DEFAULT_TARGET_REFERENCE,
                "x": _fmt(_number(point.get("坐标X(m)")) + 100.0),
                "y": _fmt(_number(point.get("坐标Y(m)")) - 50.0),
            }],
        }
        self.migration_runs.append(run)
        self.records.append({
            "id": self.next_id(),
            "point_id": int(point.get("id", 0)),
            "point_code": str(point.get("测点编号", "")),
            "reference": DEFAULT_TARGET_REFERENCE,
            "x": _fmt(_number(point.get("坐标X(m)")) + 100.0),
            "y": _fmt(_number(point.get("坐标Y(m)")) - 50.0),
            "elevation": str(point.get("高程(m)", "")),
            "status": STATUS_EFFECTIVE,
            "source": "已校核旧点",
            "credential_id": _DEFAULT_CREDENTIAL,
            "migration_run_id": run["id"],
            "derived_from": "legacy",
            "created_at": _now(),
            "note": "中断前已完成转换的已校核旧点",
        })
        point["坐标参考版本"] = DEFAULT_TARGET_REFERENCE


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------

def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _number(value: Any) -> float:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise CoordinateReferenceError(f"坐标值不是有效数字：{value!r}") from exc


def _fmt(value: float) -> str:
    return f"{value:.3f}"


def _normalise_reference(value: Any) -> str:
    text = str(value or "").strip()
    return UNKNOWN_REFERENCE if text.casefold() in _UNKNOWN_SOURCE_TOKENS else text


def _is_unknown_reference(value: Any) -> bool:
    return _normalise_reference(value) == UNKNOWN_REFERENCE


def _find_point(point_ref: Any) -> dict[str, Any] | None:
    if isinstance(point_ref, dict):
        return point_ref
    text = str(point_ref or "").strip()
    if not text:
        return None
    if text.isdigit():
        row = store.find("survey_point", int(text))
        if row is not None:
            return row
    for row in store.rows("survey_point"):
        if str(row.get("测点编号", "")) == text:
            return row
    return None


def _find_profile(profile_ref: Any) -> dict[str, Any] | None:
    if isinstance(profile_ref, dict):
        return profile_ref
    text = str(profile_ref or "").strip()
    if not text:
        return None
    if text.isdigit():
        row = store.find("profile_section", int(text))
        if row is not None:
            return row
    for row in store.rows("profile_section"):
        if str(row.get("剖面编号", "")) == text:
            return row
    return None


def _point_records(point_id: int) -> list[dict[str, Any]]:
    return [r for r in ledger.records if int(r.get("point_id", 0)) == int(point_id)]


def _effective_record(point_id: int) -> dict[str, Any] | None:
    effective = [
        r for r in _point_records(point_id)
        if r.get("status") == STATUS_EFFECTIVE and r.get("reference") != LEGACY_REFERENCE
    ]
    return effective[-1] if effective else None


def _pending_records(point_id: int) -> list[dict[str, Any]]:
    return [r for r in _point_records(point_id) if r.get("status") == STATUS_PENDING]


def _record_view(record: dict[str, Any]) -> dict[str, Any]:
    return dict(record)


def _endpoint_field(profile: dict[str, Any], role: str) -> Any:
    if role == "起点":
        return profile.get("起点测点") or profile.get("剖面起点")
    return profile.get("终点测点") or profile.get("剖面终点")


# 账本在辅助函数定义之后再实例化：初始的部分迁移数据需要按测点编号找行。
ledger = CoordinateLedger()


def reset_coordinate_ledger() -> None:
    """测试/重放辅助：清空运行期记录，恢复到初始部分迁移状态。"""
    from app.seed import SEED_ROWS

    for point in store.rows("survey_point"):
        point.pop("坐标待核", None)
        point.pop("坐标参考版本", None)
    seed_profiles = {int(row["id"]): row for row in SEED_ROWS.get("profile_section", [])}
    for profile in store.rows("profile_section"):
        for key in ("交审坐标参考版本", "交审端点追溯", "交审凭据", "交审回执", "交接状态"):
            profile.pop(key, None)
        seed_row = seed_profiles.get(int(profile.get("id", 0)))
        if seed_row is not None:
            profile["status"] = seed_row.get("status")
            profile["pending"] = seed_row.get("pending")
        profile["abnormal"] = False
    ledger.reset()


def point_snapshot(point_ref: Any) -> dict[str, Any]:
    """返回测点的旧坐标、生效坐标、参考版本和待核更正。"""
    point = _find_point(point_ref)
    if point is None:
        raise CoordinateReferenceError(f"测点 {point_ref} 不存在")
    point_id = int(point.get("id", 0))
    effective = _effective_record(point_id)
    pending = _pending_records(point_id)
    return {
        "point_id": point_id,
        "point_code": str(point.get("测点编号", "")),
        "legacy": {
            "reference": LEGACY_REFERENCE,
            "坐标X(m)": str(point.get("坐标X(m)", "")),
            "坐标Y(m)": str(point.get("坐标Y(m)", "")),
            "高程(m)": str(point.get("高程(m)", "")),
        },
        "effective": _record_view(effective) if effective else None,
        "reference": effective["reference"] if effective else LEGACY_REFERENCE,
        "reference_explicit": bool(effective),
        "pending_corrections": [_record_view(r) for r in pending],
        "coordinates_incomplete": not str(point.get("坐标X(m)", "")).strip(),
    }


# ---------------------------------------------------------------------------
# 参考版本与凭据
# ---------------------------------------------------------------------------

def list_references() -> dict[str, Any]:
    return {
        "references": list(ledger.references.values()),
        "credentials": list(ledger.credentials.values()),
        "default_target_reference": DEFAULT_TARGET_REFERENCE,
        "default_credential": _DEFAULT_CREDENTIAL,
        "migration_runs": list(ledger.migration_runs),
        "pending_corrections": [
            _record_view(r) for r in ledger.records if r.get("status") == STATUS_PENDING
        ],
    }


def get_credential(credential_id: Any) -> dict[str, Any] | None:
    text = str(credential_id or "").strip()
    if not text:
        return None
    return ledger.credentials.get(text)


def _require_credential(credential_id: Any) -> dict[str, Any]:
    credential = get_credential(credential_id)
    if credential is None:
        raise CoordinateReferenceError(
            f"坐标转换凭据 {credential_id!r} 不存在；迁移与交审都必须关联有效凭据"
        )
    return credential


# ---------------------------------------------------------------------------
# 迁移
# ---------------------------------------------------------------------------

def migrate(
    point_refs: list[Any] | None = None,
    *,
    target_reference: str = DEFAULT_TARGET_REFERENCE,
    credential_id: str | None = None,
    project_id: str = "",
    note: str = "",
) -> dict[str, Any]:
    """把裸坐标迁移到显式参考版本。

    幂等：测点在目标参考下已有生效/待核记录时跳过，绝不再次套用变换。
    """
    credential = _require_credential(credential_id)
    target = str(target_reference or credential.get("目标参考") or "").strip()
    if target != credential.get("目标参考"):
        raise CoordinateReferenceError(
            f"凭据 {credential_id} 的目标参考是 {credential.get('目标参考')}，不能迁移到 {target}"
        )
    reference = ledger.references.get(target)
    if reference is None:
        raise CoordinateReferenceError(f"目标坐标参考 {target} 未登记")
    if not reference.get("explicit"):
        raise CoordinateReferenceError(f"目标坐标参考 {target} 不是显式参考版本")

    rule = credential.get("转换规则") or {}
    dx = float(rule.get("dx", 0.0))
    dy = float(rule.get("dy", 0.0))
    source_reference = str(credential.get("源参考") or LEGACY_REFERENCE)

    if point_refs:
        points = []
        for ref in point_refs:
            point = _find_point(ref)
            if point is None:
                raise CoordinateReferenceError(f"测点 {ref} 不存在")
            points.append(point)
    else:
        points = list(store.rows("survey_point"))
        if project_id:
            points = [p for p in points if str(p.get("所属项目", "")) == project_id]

    run = {
        "id": ledger.next_id(),
        "状态": "进行中",
        "目标参考": target,
        "源参考": source_reference,
        "凭据编号": credential["凭据编号"],
        "转换规则": dict(rule),
        "创建时间": _now(),
        "说明": note,
        "结果": [],
    }
    ledger.migration_runs.append(run)

    converted = skipped = blank = 0
    for point in points:
        point_id = int(point.get("id", 0))
        code = str(point.get("测点编号", ""))
        outcome: dict[str, Any] = {"point_id": point_id, "point_code": code}

        if not str(point.get("坐标X(m)", "")).strip() or not str(point.get("坐标Y(m)", "")).strip():
            outcome.update(action="skipped_blank", message="裸坐标为空，无法迁移")
            blank += 1
            run["结果"].append(outcome)
            continue

        already = [
            r for r in _point_records(point_id)
            if r.get("reference") == target and r.get("status") in (STATUS_EFFECTIVE, STATUS_PENDING)
        ]
        if already:
            outcome.update(
                action="skipped_existing",
                message="目标参考已有坐标记录，迁移重试不重复变换",
                coordinate_record_id=already[-1]["id"],
                reference=target,
            )
            skipped += 1
            run["结果"].append(outcome)
            continue

        if _pending_records(point_id):
            outcome["待核更正"] = len(_pending_records(point_id))

        raw_x = _number(point.get("坐标X(m)"))
        raw_y = _number(point.get("坐标Y(m)"))
        record = {
            "id": ledger.next_id(),
            "point_id": point_id,
            "point_code": code,
            "reference": target,
            "x": _fmt(raw_x + dx),
            "y": _fmt(raw_y + dy),
            "elevation": str(point.get("高程(m)", "")),
            "status": STATUS_EFFECTIVE,
            "source": "裸坐标迁移",
            "credential_id": credential["凭据编号"],
            "migration_run_id": run["id"],
            "derived_from": "legacy",
            "created_at": _now(),
            "note": note,
        }
        ledger.records.append(record)
        point["坐标参考版本"] = target
        outcome.update(
            action="converted",
            message="已按凭据规则转换",
            coordinate_record_id=record["id"],
            reference=target,
            x=record["x"],
            y=record["y"],
        )
        converted += 1
        run["结果"].append(outcome)

    run["状态"] = "已完成" if converted or skipped else "无变化"
    run["统计"] = {
        "converted": converted,
        "skipped_existing": skipped,
        "skipped_blank": blank,
        "total": len(points),
    }
    return {
        "ok": True,
        "run": run,
        "converted": converted,
        "skipped_existing": skipped,
        "skipped_blank": blank,
        "target_reference": target,
        "credential": credential,
    }


# ---------------------------------------------------------------------------
# 现场更正
# ---------------------------------------------------------------------------

def record_correction(
    point_ref: Any,
    *,
    x: Any,
    y: Any,
    elevation: Any = "",
    source_reference: Any = "",
    credential_id: str | None = None,
    note: str = "",
) -> dict[str, Any]:
    """登记现场更正。

    来源参考无法确认时：保留提交的原数值，落“待核”记录，不生成新版本。
    """
    point = _find_point(point_ref)
    if point is None:
        raise CoordinateReferenceError(f"测点 {point_ref} 不存在")
    source = _normalise_reference(source_reference)

    if _is_unknown_reference(source):
        record = {
            "id": ledger.next_id(),
            "point_id": int(point.get("id", 0)),
            "point_code": str(point.get("测点编号", "")),
            "reference": UNKNOWN_REFERENCE,
            "x": str(x).strip(),
            "y": str(y).strip(),
            "elevation": str(elevation or "").strip(),
            "status": STATUS_PENDING,
            "source": "现场更正",
            "credential_id": None,
            "migration_run_id": None,
            "derived_from": None,
            "created_at": _now(),
            "note": note or "来源参考无法确认，保留原数值待测绘复核",
        }
        ledger.records.append(record)
        point["坐标待核"] = True
        return {
            "ok": True,
            "adopted": False,
            "message": "来源参考待确认：更正数值已保留并标记待核，未写入新参考版本",
            "record": _record_view(record),
            "pending": True,
        }

    if source not in ledger.references:
        raise CoordinateReferenceError(f"来源坐标参考 {source} 未登记")
    credential = _require_credential(credential_id)
    if credential.get("源参考") != source:
        raise CoordinateReferenceError(
            f"凭据 {credential['凭据编号']} 的源参考是 {credential.get('源参考')}，与更正来源 {source} 不一致"
        )
    rule = credential.get("转换规则") or {}
    target = credential.get("目标参考")
    record = {
        "id": ledger.next_id(),
        "point_id": int(point.get("id", 0)),
        "point_code": str(point.get("测点编号", "")),
        "reference": target,
        "x": _fmt(_number(x) + float(rule.get("dx", 0.0))),
        "y": _fmt(_number(y) + float(rule.get("dy", 0.0))),
        "elevation": str(elevation or "").strip(),
        "status": STATUS_EFFECTIVE,
        "source": "现场更正",
        "credential_id": credential["凭据编号"],
        "migration_run_id": None,
        "derived_from": "correction",
        "created_at": _now(),
        "note": note,
    }
    for previous in _point_records(int(point.get("id", 0))):
        if previous.get("status") == STATUS_EFFECTIVE:
            previous["status"] = STATUS_SUPERSEDED
    ledger.records.append(record)
    point["坐标参考版本"] = target
    point.pop("坐标待核", None)
    return {
        "ok": True,
        "adopted": True,
        "message": "现场更正已按凭据转换并生效",
        "record": _record_view(record),
        "pending": False,
    }


# ---------------------------------------------------------------------------
# 历史回读
# ---------------------------------------------------------------------------

def history(point_ref: Any) -> dict[str, Any]:
    point = _find_point(point_ref)
    if point is None:
        raise CoordinateReferenceError(f"测点 {point_ref} 不存在")
    point_id = int(point.get("id", 0))
    records = _point_records(point_id)
    return {
        "point": dict(point),
        "legacy": {
            "reference": LEGACY_REFERENCE,
            "坐标X(m)": str(point.get("坐标X(m)", "")),
            "坐标Y(m)": str(point.get("坐标Y(m)", "")),
            "高程(m)": str(point.get("高程(m)", "")),
            "read_path": "legacy",  # 旧读取方式保持不变
        },
        "effective": _record_view(_effective_record(point_id)) if _effective_record(point_id) else None,
        "pending_corrections": [_record_view(r) for r in _pending_records(point_id)],
        "records": [_record_view(r) for r in records],
        "migration_runs": [
            run for run in ledger.migration_runs
            if any(int(item.get("point_id", 0)) == point_id for item in run.get("结果", []))
        ],
    }


# ---------------------------------------------------------------------------
# 剖面交审
# ---------------------------------------------------------------------------

def _profile_endpoints(profile: dict[str, Any]) -> list[dict[str, Any]]:
    endpoints: list[dict[str, Any]] = []
    for role in ("起点", "终点"):
        raw = _endpoint_field(profile, role)
        entry: dict[str, Any] = {"role": role, "raw": str(raw or "")}
        point = _find_point(raw)
        if point is None:
            entry.update(
                point_id=None, point_code=str(raw or ""), found=False,
                reference=None, reference_explicit=False,
                effective=None, pending_corrections=[],
            )
            endpoints.append(entry)
            continue
        snapshot = point_snapshot(point)
        entry.update({
            "found": True,
            "point_id": snapshot["point_id"],
            "point_code": snapshot["point_code"],
            "legacy": snapshot["legacy"],
            "effective": snapshot["effective"],
            "reference": snapshot["reference"],
            "reference_explicit": snapshot["reference_explicit"],
            "pending_corrections": snapshot["pending_corrections"],
            "coordinates_incomplete": snapshot["coordinates_incomplete"],
        })
        endpoints.append(entry)
    return endpoints


def _profile_trace(profile: dict[str, Any], endpoints: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "role": ep["role"],
            "测点编号": ep.get("point_code", ""),
            "coordinate_record_id": (ep.get("effective") or {}).get("id"),
            "reference": ep.get("reference"),
            "x": (ep.get("effective") or {}).get("x"),
            "y": (ep.get("effective") or {}).get("y"),
        }
        for ep in endpoints
    ]


def _latest_receipt(profile_id: int) -> dict[str, Any] | None:
    matched = [r for r in ledger.receipts if int(r.get("profile_id", 0)) == int(profile_id)]
    return matched[-1] if matched else None


def coordinate_trace(profile_ref: Any) -> dict[str, Any]:
    profile = _find_profile(profile_ref)
    if profile is None:
        raise CoordinateReferenceError(f"剖面 {profile_ref} 不存在")
    endpoints = _profile_endpoints(profile)
    trace = _profile_trace(profile, endpoints)
    references = {item["reference"] for item in trace if item["reference"]}
    return {
        "profile_id": int(profile.get("id", 0)),
        "剖面编号": profile.get("剖面编号", ""),
        "endpoints": trace,
        "references": sorted(references),
        "same_reference": len(references) == 1 and all(item["reference_explicit"] for item in endpoints),
        "交审坐标参考版本": profile.get("交审坐标参考版本"),
        "交审端点追溯": profile.get("交审端点追溯"),
    }


def review_receipt(profile_ref: Any) -> dict[str, Any] | None:
    profile = _find_profile(profile_ref)
    if profile is None:
        raise CoordinateReferenceError(f"剖面 {profile_ref} 不存在")
    return _latest_receipt(int(profile.get("id", 0)))


def submit_review(
    profile_ref: Any,
    *,
    credential_id: str | None = None,
    remark: str = "",
) -> dict[str, Any]:
    """剖面交审：关联转换凭据，核对两端参考版本，返回交审回执。"""
    profile = _find_profile(profile_ref)
    if profile is None:
        raise CoordinateReferenceError(f"剖面 {profile_ref} 不存在")
    profile_id = int(profile.get("id", 0))
    endpoints = _profile_endpoints(profile)
    blocking: list[str] = []
    notes: list[str] = []

    credential = get_credential(credential_id)
    if credential is None:
        blocking.append("交审必须关联有效的坐标转换凭据")
    credential_ok = credential is not None

    reference_values = [
        ep["reference"] for ep in endpoints if ep.get("found")
    ]
    same_reference = (
        len(reference_values) == 2
        and all(ep.get("reference_explicit") for ep in endpoints if ep.get("found"))
        and len(set(reference_values)) == 1
    )

    for ep in endpoints:
        if not ep.get("found"):
            blocking.append(f"{ep['role']}端点 {ep['raw'] or '（空）'} 未关联测绘测点")
        elif ep.get("coordinates_incomplete"):
            blocking.append(f"{ep['role']}端点 {ep['point_code']} 裸坐标为空，无法核校")
        elif not ep.get("reference_explicit"):
            blocking.append(
                f"{ep['role']}端点 {ep['point_code']} 尚无显式坐标参考版本，不能与新参考混配"
            )

    if len(reference_values) == 2 and not same_reference:
        blocking.append(
            "两端坐标参考不一致："
            f"{reference_values[0]} / {reference_values[1]}；不允许旧参考值直接配新参考值"
        )
    elif len(reference_values) == 2 and same_reference and credential is not None:
        if reference_values[0] != credential.get("目标参考"):
            blocking.append(
                f"凭据 {credential['凭据编号']} 的目标参考 {credential.get('目标参考')} "
                f"与端点参考 {reference_values[0]} 不一致"
            )

    if credential is not None:
        for ep in endpoints:
            record = ep.get("effective") or {}
            record_credential = record.get("credential_id")
            if record_credential and record_credential != credential["凭据编号"]:
                blocking.append(
                    f"{ep['role']}端点 {ep['point_code']} 的转换凭据 "
                    f"{record_credential} 与交审凭据 {credential['凭据编号']} 不一致"
                )

    pending_corrections = [
        {"role": ep["role"], **correction}
        for ep in endpoints
        for correction in ep.get("pending_corrections", [])
    ]
    continue_on_verified = same_reference and all(
        ep.get("reference_explicit") for ep in endpoints if ep.get("found")
    ) and len([ep for ep in endpoints if ep.get("found")]) == 2

    if pending_corrections:
        notes.append(
            "端点存在来源参考待确认的现场更正：已保留原数值并标记待核，"
            "未直接贴成新版本；本轮按已校核旧点续办"
        )

    can_submit = continue_on_verified and credential_ok and not blocking
    receipt = {
        "receipt_id": ledger.next_id(),
        "profile_id": profile_id,
        "剖面编号": profile.get("剖面编号", ""),
        "credential_id": credential["凭据编号"] if credential else None,
        "credential": credential,
        "credential_ok": credential_ok,
        "endpoints": endpoints,
        "endpoint_trace": _profile_trace(profile, endpoints),
        "reference": reference_values[0] if same_reference else None,
        "references": reference_values,
        "same_reference": same_reference,
        "pending_corrections": pending_corrections,
        "continue_on_verified_points": continue_on_verified,
        "可按已校核旧点续办": continue_on_verified,
        "can_submit": can_submit,
        "可交审": can_submit,
        "blocking_reasons": blocking,
        "notes": notes,
        "remark": remark,
        "issued_at": _now(),
    }
    ledger.receipts.append(receipt)

    if can_submit:
        profile["status"] = "已提交"
        profile["pending"] = True
        profile["交审坐标参考版本"] = receipt["reference"]
        profile["交审端点追溯"] = receipt["endpoint_trace"]
        profile["交审凭据"] = receipt["credential_id"]
        profile["交审回执"] = receipt["receipt_id"]
        message = "剖面已提交审核，两端坐标参考一致"
    else:
        message = "剖面暂不能交审：" + "；".join(blocking or ["两端参考版本未满足同一显式参考"])
        if pending_corrections:
            message += "（现场更正待核，按已校核旧点续办）"

    return {
        "ok": can_submit,
        "message": message,
        "receipt": receipt,
    }


# ---------------------------------------------------------------------------
# 交接：附旧记录返测绘复核
# ---------------------------------------------------------------------------

def handover(
    profile_ref: Any,
    *,
    reason: str = "",
    attach_old_records: bool = True,
) -> dict[str, Any]:
    profile = _find_profile(profile_ref)
    if profile is None:
        raise CoordinateReferenceError(f"剖面 {profile_ref} 不存在")
    endpoints = _profile_endpoints(profile)
    old_records: list[dict[str, Any]] = []
    if attach_old_records:
        for ep in endpoints:
            point = _find_point(ep.get("raw"))
            if point is None:
                continue
            snapshot = point_snapshot(point)
            old_records.append({
                "role": ep["role"],
                "point_id": snapshot["point_id"],
                "point_code": snapshot["point_code"],
                "legacy": snapshot["legacy"],
                "effective": snapshot["effective"],
                "pending_corrections": snapshot["pending_corrections"],
                "records": [_record_view(r) for r in _point_records(snapshot["point_id"])],
            })
    handover_record = {
        "id": ledger.next_id(),
        "profile_id": int(profile.get("id", 0)),
        "剖面编号": profile.get("剖面编号", ""),
        "reason": reason or "坐标参考待核，退回测绘复核",
        "target": "测绘复核",
        "old_records": old_records,
        "created_at": _now(),
    }
    ledger.handovers.append(handover_record)
    profile["交接状态"] = "已返测绘复核"
    profile["abnormal"] = True
    return {
        "ok": True,
        "message": "剖面已连同旧记录返测绘复核",
        "handover": handover_record,
        "旧记录": old_records,
    }
