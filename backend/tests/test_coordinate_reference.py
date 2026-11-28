"""坐标参考迁移、剖面交审与历史回读测试。

覆盖场景：
- 一对端点补本地参考系，规则 X+100 / Y-50；
- 迁移期间第二端收到来源不明的现场更正；
- 迁移重试后核对实际坐标、图幅交审和历史回读。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import coordinate_reference as coords

client = TestClient(app)


@pytest.fixture(autouse=True)
def _fresh_ledger():
    coords.reset_coordinate_ledger()
    response = client.post("/api/coordinate-reference/migrate", json={
        "point_refs": ["CP-A1", "CP-A2"],
        "credential_id": "CRED-LOCAL-V1-001",
        "note": "补本地参考系",
    })
    assert response.status_code == 200, response.text
    yield
    coords.reset_coordinate_ledger()


def _history(code: str) -> dict:
    response = client.get(f"/api/coordinate-reference/points/{code}/history")
    assert response.status_code == 200, response.text
    return response.json()


def _submit(profile: str = "PM-A-N") -> dict:
    response = client.post(
        f"/api/coordinate-reference/profiles/{profile}/submit-review",
        json={"credential_id": "CRED-LOCAL-V1-001"},
    )
    assert response.status_code == 200, response.text
    return response.json()


class TestMigration:
    def test_pair_converted_with_declared_rule(self):
        a1 = _history("CP-A1")
        a2 = _history("CP-A2")
        # CP-A1 是中断前已转换的点，重试不得再套一轮变换。
        assert a1["effective"]["x"] == "512445.678"
        assert a1["effective"]["y"] == "3456739.012"
        # CP-A2 按 X+100 / Y-50 转换。
        assert a2["effective"]["x"] == "512480.200"
        assert a2["effective"]["y"] == "3456750.500"
        assert a2["effective"]["reference"] == "LOCAL-V1"

    def test_legacy_read_path_preserved(self):
        a2 = _history("CP-A2")
        assert a2["legacy"]["坐标X(m)"] == "512380.200"
        assert a2["legacy"]["坐标Y(m)"] == "3456800.500"
        assert a2["point"]["坐标X(m)"] == "512380.200"
        assert a2["legacy"]["reference"] == "LOCAL-RAW"

    def test_retry_is_idempotent(self):
        before = _history("CP-A2")["records"]
        response = client.post("/api/coordinate-reference/migrate", json={
            "point_refs": ["CP-A1", "CP-A2"],
            "credential_id": "CRED-LOCAL-V1-001",
        })
        payload = response.json()
        assert payload["converted"] == 0
        assert payload["skipped_existing"] == 2
        after = _history("CP-A2")["records"]
        assert len(after) == len(before)
        assert _history("CP-A2")["effective"]["x"] == "512480.200"

    def test_migration_requires_credential(self):
        response = client.post("/api/coordinate-reference/migrate", json={
            "point_refs": ["CP-B1"],
            "credential_id": "CRED-NOT-EXIST",
        })
        assert response.status_code == 400


class TestUnknownSourceCorrection:
    def test_unknown_source_kept_as_pending(self):
        response = client.post(
            "/api/coordinate-reference/points/CP-A2/corrections",
            json={"x": "512381.000", "y": "3456801.000", "source_reference": ""},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["adopted"] is False
        assert payload["pending"] is True
        assert payload["record"]["reference"] == "待确认"

        history = _history("CP-A2")
        # 原数值保留，生效版本没有被来源不明的更正覆盖。
        assert history["legacy"]["坐标X(m)"] == "512380.200"
        assert history["effective"]["x"] == "512480.200"
        assert len(history["pending_corrections"]) == 1
        assert history["pending_corrections"][0]["x"] == "512381.000"

    def test_retry_does_not_promote_pending_correction(self):
        client.post(
            "/api/coordinate-reference/points/CP-A2/corrections",
            json={"x": "512381.000", "y": "3456801.000", "source_reference": "来源不明"},
        )
        response = client.post("/api/coordinate-reference/migrate", json={
            "point_refs": ["CP-A2"],
            "credential_id": "CRED-LOCAL-V1-001",
        })
        assert response.json()["converted"] == 0
        history = _history("CP-A2")
        assert history["effective"]["reference"] == "LOCAL-V1"
        assert history["effective"]["x"] == "512480.200"
        assert history["pending_corrections"][0]["status"] == "待核"

    def test_review_receipt_notes_pending_but_allows_verified_points(self):
        client.post(
            "/api/coordinate-reference/points/CP-A2/corrections",
            json={"x": "512381.000", "y": "3456801.000", "source_reference": ""},
        )
        result = _submit()
        receipt = result["receipt"]
        assert receipt["can_submit"] is True
        assert receipt["same_reference"] is True
        assert receipt["reference"] == "LOCAL-V1"
        assert receipt["pending_corrections"]
        assert receipt["credential_id"] == "CRED-LOCAL-V1-001"


class TestProfileReview:
    def test_profile_with_same_reference_can_be_submitted(self):
        result = _submit()
        assert result["ok"] is True
        receipt = result["receipt"]
        assert receipt["can_submit"] is True
        assert {ep["reference"] for ep in receipt["endpoints"]} == {"LOCAL-V1"}

        profile = client.get("/api/profile_section/1").json()
        assert profile["status"] == "已提交"
        assert profile["交审坐标参考版本"] == "LOCAL-V1"
        assert profile["交审凭据"] == "CRED-LOCAL-V1-001"
        assert profile["交审回执"] == receipt["receipt_id"]
        assert len(profile["交审端点追溯"]) == 2

    def test_mixed_references_blocked(self):
        # 把一个已迁移点退回成只有裸坐标的参考，构造旧参考配新参考。
        coords.ledger.records = [
            r for r in coords.ledger.records
            if not (r["point_code"] == "CP-A2" and r["status"] == coords.STATUS_EFFECTIVE)
        ]
        result = _submit()
        assert result["ok"] is False
        receipt = result["receipt"]
        assert receipt["can_submit"] is False
        assert receipt["same_reference"] is False
        assert receipt["reference"] is None
        assert any("不允许旧参考值直接配新参考值" in reason
                   for reason in receipt["blocking_reasons"])

        profile = client.get("/api/profile_section/1").json()
        assert profile["status"] != "已提交"

    def test_missing_credential_blocked(self):
        response = client.post(
            "/api/coordinate-reference/profiles/PM-A-N/submit-review", json={})
        payload = response.json()
        assert payload["ok"] is False
        assert payload["receipt"]["credential_ok"] is False

    def test_receipt_readable_after_submission(self):
        receipt = _submit()["receipt"]
        fetched = client.get("/api/coordinate-reference/profiles/PM-A-N/receipt").json()
        assert fetched["receipt_id"] == receipt["receipt_id"]

    def test_trace_is_same_reference_for_effective_profile(self):
        _submit()
        trace = client.get("/api/coordinate-reference/profiles/PM-A-N/trace").json()
        assert trace["same_reference"] is True
        assert trace["references"] == ["LOCAL-V1"]
        assert all(item["coordinate_record_id"] for item in trace["endpoints"])


class TestHandover:
    def test_handover_returns_old_records(self):
        client.post(
            "/api/coordinate-reference/points/CP-A2/corrections",
            json={"x": "512381.000", "y": "3456801.000", "source_reference": ""},
        )
        response = client.post(
            "/api/coordinate-reference/profiles/PM-A-N/handover",
            json={"reason": "第二端更正来源待确认"},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["handover"]["target"] == "测绘复核"
        assert len(payload["旧记录"]) == 2
        a2 = [r for r in payload["旧记录"] if r["point_code"] == "CP-A2"][0]
        assert a2["legacy"]["坐标X(m)"] == "512380.200"
        assert a2["pending_corrections"]
