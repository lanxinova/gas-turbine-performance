"""验证 gas-metering-lineage/v1 血缘核验、ISO 2314 / 联合循环情景试算与 turbine-output 跨系统契约。"""
from __future__ import annotations

from app.models.performance import PerformanceCalculation
from app.models.reading import OperationReading
from app.services.gas_lineage_preview import (
    EXPECTED_SCHEMA_VERSION,
    compute_lineage_sha256,
)


def _signed_lineage(**overrides) -> dict:
    body = {
        "schema_version": EXPECTED_SCHEMA_VERSION,
        "source_system": "gas-fuel-metering",
        "source_instance": "gas-fuel-metering-local",
        "station_code": "MS-01",
        "station_name": "一号燃机进气计量站",
        "gas_source_code": "SRC-001",
        "gc_analyzer_code": "GC-01",
        "metering_reading_id": 101,
        "gc_reading_id": 202,
        "metering_ts_utc": "2026-12-01T08:00:00Z",
        "gc_ts_utc": "2026-12-01T08:05:00Z",
        "time_gap_seconds": 300.0,
        "operator_timezone": "Asia/Shanghai",
        "time_evidence": "值班记录按北京时间核对",
        "reference_condition": {
            "reference_temp_c": 20.0,
            "reference_pressure_kpa": 101.325,
            "combustion_ref_temp_c": 25.0,
            "humidity_basis": "dry",
            "standard_code": "GB/T 11062-2014 & GB/T 22634",
        },
        "metering": {
            "actual_volume_rate_m3h": 2100.0,
            "normal_volume_rate_nm3h": 65000.0,
            "absolute_pressure_kpa": 3101.32,
            "temperature_c": 22.0,
            "source": "PRIMARY",
            "validity": "VALID",
        },
        "gas_quality": {
            "lhv_mj_nm3": 35.88,
            "lhv_kj_nm3": 35880.0,
            "hhv_mj_nm3": 39.8,
            "hhv_kj_nm3": 39800.0,
            "wobbe_mj_nm3": 48.2,
            "wobbe_kj_nm3": 48200.0,
            "density_kg_nm3": 0.71,
            "ch4_pct": 94.5,
            "validity": "VALID",
        },
        "thermal_input_mw": 647.8333,
        "calibration_snapshots": {
            "metering_station": {"verified_until_utc": "2027-06-01T00:00:00Z", "status": "VALID"},
            "gc_analyzer": {"verified_until_utc": "2027-05-01T00:00:00Z", "status": "VALID"},
        },
        "boundary_notice": {
            "is_simulated_or_offline_export": True,
            "not_dcs_custody_settlement": True,
        },
    }
    body.update(overrides)
    return {**body, "content_sha256": compute_lineage_sha256(body)}


def test_gas_lineage_preview_iso_combined_cycle_and_readonly(client, auth, db_session):
    lineage = _signed_lineage()
    payload = {
        "gas_turbine_code": "GT-01",
        "measured_gt_power_mw": 265.0,
        "measured_st_power_mw": 120.0,
        "ambient_temp_c": 25.0,
        "ambient_pressure_kpa": 100.8,
        "relative_humidity": 0.65,
        "lineage": lineage,
    }

    # 未鉴权 401
    assert client.post("/api/v1/integration/fuel-lineage/preview", json=payload).status_code == 401

    res = client.post("/api/v1/integration/fuel-lineage/preview", headers=auth, json=payload)
    assert res.status_code == 200, res.text
    out = res.json()
    assert out["digest_verified"] is True
    assert out["content_sha256"] == lineage["content_sha256"]
    assert out["iso_2314_preview"]["corrected_power_mw"] > 265.0
    assert out["iso_2314_preview"]["corrected_efficiency"] > 0.35
    assert out["combined_cycle_preview"]["cc_unit_code"] == "CC-01"
    assert out["combined_cycle_preview"]["cc_total_power_mw"] == 385.0
    assert 0.50 < out["combined_cycle_preview"]["cc_efficiency"] < 0.70
    assert out["warnings"] == []

    # 只读试算：不得向读数表或性能计算表写入任何记录
    assert db_session.query(OperationReading).count() == 0
    assert db_session.query(PerformanceCalculation).count() == 0


def test_gas_lineage_preview_rejects_tamper_unit_mismatch_and_flags_warnings(client, auth):
    # 1. 摘要篡改拒绝 422
    tampered = _signed_lineage()
    tampered["gas_quality"]["lhv_kj_nm3"] = 36500.0
    r_tamper = client.post(
        "/api/v1/integration/fuel-lineage/preview",
        headers=auth,
        json={"gas_turbine_code": "GT-01", "measured_gt_power_mw": 260.0, "lineage": tampered},
    )
    assert r_tamper.status_code == 422
    assert "SHA-256" in r_tamper.json()["detail"]

    # 2. 双单位不一致（即使重新签名）拒绝 422
    bad_unit = _signed_lineage(
        gas_quality={
            "lhv_mj_nm3": 35.88,
            "lhv_kj_nm3": 35.88,  # 错把 MJ 当 kJ
            "hhv_mj_nm3": 39.8,
            "hhv_kj_nm3": 39800.0,
            "wobbe_mj_nm3": 48.2,
            "wobbe_kj_nm3": 48200.0,
            "density_kg_nm3": 0.71,
            "ch4_pct": 94.5,
            "validity": "VALID",
        }
    )
    r_unit = client.post(
        "/api/v1/integration/fuel-lineage/preview",
        headers=auth,
        json={"gas_turbine_code": "GT-01", "measured_gt_power_mw": 260.0, "lineage": bad_unit},
    )
    assert r_unit.status_code == 422

    # 3. 过期检定 + 沃泊指数偏离 >5% 触发显式告警
    warn_lineage = _signed_lineage(
        gas_quality={
            "lhv_mj_nm3": 39.2,
            "lhv_kj_nm3": 39200.0,
            "hhv_mj_nm3": 43.0,
            "hhv_kj_nm3": 43000.0,
            "wobbe_mj_nm3": 52.5,
            "wobbe_kj_nm3": 52500.0,
            "density_kg_nm3": 0.76,
            "ch4_pct": 87.0,
            "validity": "VALID",
        },
        calibration_snapshots={
            "metering_station": {"verified_until_utc": "2025-01-01T00:00:00Z", "status": "EXPIRED"},
            "gc_analyzer": {"verified_until_utc": "2027-05-01T00:00:00Z", "status": "VALID"},
        },
    )
    r_warn = client.post(
        "/api/v1/integration/fuel-lineage/preview",
        headers=auth,
        json={"gas_turbine_code": "GT-01", "measured_gt_power_mw": 270.0, "lineage": warn_lineage},
    )
    assert r_warn.status_code == 200, r_warn.text
    warnings = r_warn.json()["warnings"]
    assert len(warnings) == 2
    assert any("沃泊指数" in w for w in warnings)
    assert any("EXPIRED" in w for w in warnings)


def test_integration_turbine_output_endpoint(client):
    assert client.get("/api/v1/integration/turbine-output").status_code == 403
    res = client.get(
        "/api/v1/integration/turbine-output",
        headers={"X-Integration-Secret": "gtp-integration-shared-secret"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["code"] == 200
    assert len(body["data"]["turbines"]) == 1
    assert body["data"]["turbines"][0]["gas_turbine_code"] == "GT-01"


def test_browser_text_preserves_digest_and_bounds_output(client, auth):
    import json

    lineage = _signed_lineage()
    payload = {
        "gas_turbine_code": "GT-01",
        "measured_gt_power_mw": 265,
        "lineage": json.dumps(lineage, ensure_ascii=False),
    }
    url = "/api/v1/integration/fuel-lineage/preview"
    success = client.post(url, headers=auth, json=payload)
    assert success.status_code == 200, success.text
    assert success.json()["content_sha256"] == lineage["content_sha256"]
    excessive = client.post(url, headers=auth, json={**payload, "measured_st_power_mw": 550})
    assert excessive.status_code == 422
    assert "总出力" in excessive.json()["detail"]
    lineage["station_name"] = "changed"
    assert client.post(url, headers=auth, json={**payload, "lineage": json.dumps(lineage)}).status_code == 422
