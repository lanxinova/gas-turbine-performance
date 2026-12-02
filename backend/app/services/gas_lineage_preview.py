"""燃气计量热值血缘（gas-metering-lineage/v1）核验与 ISO 2314 / 联合循环只读情景试算。"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, Json

from app.services.performance_calc import (
    combined_cycle_efficiency,
    fuel_energy_input_kw,
    iso_correct,
)

EXPECTED_SCHEMA_VERSION = "gas-metering-lineage/v1"
STD_REF_PRESSURE_KPA = 101.325
ALLOWED_REF_TEMPS_C = (0.0, 15.0, 20.0)


def _finite(value: Any) -> Any:
    if isinstance(value, bool):
        raise ValueError("数值字段不能为布尔值")
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value


FiniteNum = Annotated[float, BeforeValidator(_finite), Field(allow_inf_nan=False)]


def compute_lineage_sha256(body_without_digest: dict[str, Any]) -> str:
    canonical = json.dumps(
        body_without_digest,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


class GasLineagePreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gas_turbine_code: Annotated[str, Field(min_length=1, max_length=16, pattern=r"\S")]
    measured_gt_power_mw: Annotated[FiniteNum, Field(gt=0, le=1000)]
    measured_st_power_mw: Annotated[FiniteNum, Field(ge=0, le=600)] = 0.0
    ambient_temp_c: Annotated[FiniteNum, Field(ge=-40, le=60)] = 15.0
    ambient_pressure_kpa: Annotated[FiniteNum, Field(ge=70, le=115)] = 101.325
    relative_humidity: Annotated[FiniteNum, Field(ge=0.0, le=1.0)] = 0.60
    nominal_wobbe_kj_nm3: Annotated[FiniteNum, Field(ge=35000, le=60000)] = 48000.0
    lineage: dict[str, Any] | Json[dict[str, Any]]


def verify_and_preview_gas_lineage(
    *,
    req: GasLineagePreviewRequest,
    turbine,
    cc_unit=None,
) -> dict[str, Any]:
    lineage = req.lineage
    if lineage.get("schema_version") != EXPECTED_SCHEMA_VERSION:
        raise ValueError(f"不支持的血缘协议版本，仅接受 {EXPECTED_SCHEMA_VERSION}")

    provided_digest = lineage.get("content_sha256")
    if not isinstance(provided_digest, str) or len(provided_digest) != 64:
        raise ValueError("缺少合法的 64 位 SHA-256 内容摘要")

    body_without_digest = {k: v for k, v in lineage.items() if k != "content_sha256"}
    expected_digest = compute_lineage_sha256(body_without_digest)
    if provided_digest.lower() != expected_digest:
        raise ValueError("血缘载荷 SHA-256 摘要校验失败：内容已被修改或字段丢失")

    ref = lineage.get("reference_condition")
    metering = lineage.get("metering")
    quality = lineage.get("gas_quality")
    if not isinstance(ref, dict) or not isinstance(metering, dict) or not isinstance(quality, dict):
        raise ValueError("血缘载荷缺少 reference_condition、metering 或 gas_quality 结构")

    if metering.get("validity") != "VALID" or quality.get("validity") != "VALID":
        raise ValueError("仅接受计量与色谱有效性均为 VALID 的血缘载荷")

    ref_temp_c = float(ref.get("reference_temp_c", -999))
    ref_press_kpa = float(ref.get("reference_pressure_kpa", -999))
    if abs(ref_press_kpa - STD_REF_PRESSURE_KPA) > 0.1:
        raise ValueError(f"参比压力必须为 {STD_REF_PRESSURE_KPA} kPa，收到 {ref_press_kpa}")
    if not any(abs(ref_temp_c - allowed) < 1e-6 for allowed in ALLOWED_REF_TEMPS_C):
        raise ValueError(f"参比温度仅支持 {ALLOWED_REF_TEMPS_C} ℃，收到 {ref_temp_c}")

    flow_nm3h = float(metering["normal_volume_rate_nm3h"])
    lhv_mj = float(quality["lhv_mj_nm3"])
    lhv_kj = float(quality["lhv_kj_nm3"])
    wobbe_mj = float(quality["wobbe_mj_nm3"])
    wobbe_kj = float(quality["wobbe_kj_nm3"])

    for name, val in (
        ("normal_volume_rate_nm3h", flow_nm3h),
        ("lhv_mj_nm3", lhv_mj),
        ("lhv_kj_nm3", lhv_kj),
        ("wobbe_mj_nm3", wobbe_mj),
        ("wobbe_kj_nm3", wobbe_kj),
    ):
        if not math.isfinite(val) or val <= 0:
            raise ValueError(f"{name} 必须为有限正数")

    if abs(lhv_kj - lhv_mj * 1000.0) > 1.5:
        raise ValueError("热值双单位不一致：lhv_kj_nm3 与 lhv_mj_nm3 * 1000 偏差超限")
    if abs(wobbe_kj - wobbe_mj * 1000.0) > 1.5:
        raise ValueError("沃泊指数双单位不一致：wobbe_kj_nm3 与 wobbe_mj_nm3 * 1000 偏差超限")

    if not (25000.0 <= lhv_kj <= 48000.0):
        raise ValueError(f"低位热值 {lhv_kj} kJ/Nm³ 超出天然气物理合理区间 [25000, 48000]")
    if not (35000.0 <= wobbe_kj <= 60000.0):
        raise ValueError(f"沃泊指数 {wobbe_kj} kJ/Nm³ 超出天然气物理合理区间 [35000, 60000]")

    # 若上游使用非 20℃ 标况，按理想气体温度比折算到 20℃ 标准态（保证体积流量×热值总热量严格守恒）
    basis_factor = (20.0 + 273.15) / (ref_temp_c + 273.15)
    norm_flow_20c = flow_nm3h * basis_factor
    norm_lhv_20c_kj = lhv_kj / basis_factor

    iso_res = iso_correct(
        measured_power_mw=req.measured_gt_power_mw,
        fuel_flow_nm3_h=norm_flow_20c,
        fuel_lhv_kj_nm3=norm_lhv_20c_kj,
        ambient_temp_c=req.ambient_temp_c,
        ambient_pressure_kpa=req.ambient_pressure_kpa,
        relative_humidity=req.relative_humidity,
    )
    q_in_kw = fuel_energy_input_kw(norm_flow_20c, norm_lhv_20c_kj)

    if (req.measured_gt_power_mw + req.measured_st_power_mw) * 1000 > q_in_kw:
        raise ValueError("机组总出力超过燃料热输入，请核对功率及选用的计量范围")

    cc_eff = None
    cc_total_mw = None
    if req.measured_st_power_mw > 0:
        cc_total_mw = round(req.measured_gt_power_mw + req.measured_st_power_mw, 3)
        cc_eff = round(combined_cycle_efficiency(req.measured_gt_power_mw, req.measured_st_power_mw, q_in_kw), 4)

    wobbe_dev_pct = round((wobbe_kj - req.nominal_wobbe_kj_nm3) / req.nominal_wobbe_kj_nm3 * 100.0, 2)
    warnings: list[str] = []
    if abs(wobbe_dev_pct) > 5.0:
        warnings.append(
            f"沃泊指数相对基准 {req.nominal_wobbe_kj_nm3} kJ/Nm³ 偏离 {wobbe_dev_pct:+.2f}%（超 ±5% 燃烧稳定警戒带）"
        )
    cal_snaps = lineage.get("calibration_snapshots") or {}
    if isinstance(cal_snaps, dict):
        if (cal_snaps.get("metering_station") or {}).get("status") == "EXPIRED":
            warnings.append("上游计量站法定检定状态为 EXPIRED，试算结果仅作参考")
        if (cal_snaps.get("gc_analyzer") or {}).get("status") == "EXPIRED":
            warnings.append("上游气相色谱仪检定状态为 EXPIRED，热值口径需人工复核")

    power_dev_pct = round(
        (iso_res.corrected_power_mw - turbine.rated_power_mw) / turbine.rated_power_mw * 100.0,
        2,
    )
    hr_dev_pct = round(
        (iso_res.corrected_heat_rate_kj_kwh - turbine.rated_heat_rate_kj_kwh) / turbine.rated_heat_rate_kj_kwh * 100.0,
        2,
    )

    return {
        "scope": "readonly_gas_lineage_scenario_preview",
        "digest_verified": True,
        "content_sha256": expected_digest,
        "lineage_source": {
            "source_system": lineage.get("source_system"),
            "source_instance": lineage.get("source_instance"),
            "station_code": lineage.get("station_code"),
            "gas_source_code": lineage.get("gas_source_code"),
            "gc_analyzer_code": lineage.get("gc_analyzer_code"),
            "metering_reading_id": lineage.get("metering_reading_id"),
            "gc_reading_id": lineage.get("gc_reading_id"),
            "metering_ts_utc": lineage.get("metering_ts_utc"),
            "gc_ts_utc": lineage.get("gc_ts_utc"),
            "operator_timezone": lineage.get("operator_timezone"),
            "time_evidence": lineage.get("time_evidence"),
        },
        "basis_alignment": {
            "upstream_reference_temp_c": ref_temp_c,
            "normalized_reference_temp_c": 20.0,
            "basis_conversion_factor": round(basis_factor, 6),
            "normalized_flow_nm3h": round(norm_flow_20c, 3),
            "normalized_lhv_kj_nm3": round(norm_lhv_20c_kj, 2),
            "fuel_thermal_input_mw": round(q_in_kw / 1000.0, 4),
            "wobbe_kj_nm3": wobbe_kj,
            "wobbe_deviation_pct": wobbe_dev_pct,
        },
        "gas_turbine": {
            "code": turbine.code,
            "name": turbine.name,
            "rated_power_mw": turbine.rated_power_mw,
            "rated_heat_rate_kj_kwh": turbine.rated_heat_rate_kj_kwh,
            "rated_efficiency": turbine.rated_efficiency,
        },
        "iso_2314_preview": {
            "measured_power_mw": round(iso_res.measured_power_mw, 3),
            "corrected_power_mw": round(iso_res.corrected_power_mw, 3),
            "measured_heat_rate_kj_kwh": round(iso_res.measured_heat_rate_kj_kwh, 2),
            "corrected_heat_rate_kj_kwh": round(iso_res.corrected_heat_rate_kj_kwh, 2),
            "measured_efficiency": round(iso_res.measured_efficiency, 4),
            "corrected_efficiency": round(iso_res.corrected_efficiency, 4),
            "power_deviation_vs_rated_pct": power_dev_pct,
            "heat_rate_deviation_vs_rated_pct": hr_dev_pct,
            "temp_correction": round(iso_res.temp_correction, 5),
            "pressure_correction": round(iso_res.pressure_correction, 5),
            "humidity_correction": round(iso_res.humidity_correction, 5),
        },
        "combined_cycle_preview": {
            "cc_unit_code": cc_unit.code if cc_unit else None,
            "rated_cc_efficiency": cc_unit.rated_cc_efficiency if cc_unit else None,
            "measured_st_power_mw": req.measured_st_power_mw,
            "cc_total_power_mw": cc_total_mw,
            "cc_efficiency": cc_eff,
        },
        "warnings": warnings,
        "boundary_notice": "只读模拟情景试算：不写入运行读数或性能台账，不接入现场 DCS/贸易结算系统。",
    }
