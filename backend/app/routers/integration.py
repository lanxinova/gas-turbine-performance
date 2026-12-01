"""跨系统接入接口

接收与提供燃气条线跨系统能力：
  - POST /fuel-update          : gas-fuel-metering 推送最新燃料 LHV / Wobbe（刷新缓存，带物理范围校验）
  - POST /fuel-lineage/preview : 核验 gas-metering-lineage/v1 血缘摘要并执行只读 ISO 2314 / 联合循环情景试算
  - GET  /turbine-output       : 向 gas-fuel-metering 返回燃机最新实测出力与性能快照
"""
from __future__ import annotations

import math

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.equipment import CombinedCycleUnit, GasTurbine
from app.models.performance import PerformanceCalculation
from app.models.user import User
from app.services.gas_lineage_preview import (
    GasLineagePreviewRequest,
    verify_and_preview_gas_lineage,
)

router = APIRouter()


class FuelUpdatePayload(BaseModel):
    gas_source_code: str = Field(..., min_length=1, max_length=32)
    lhv_kj_nm3: float = Field(..., ge=20000.0, le=55000.0, allow_inf_nan=False)
    wobbe_index_kj_nm3: float | None = Field(default=None, ge=30000.0, le=65000.0, allow_inf_nan=False)
    timestamp: str = Field(..., min_length=1, max_length=64)

    @field_validator("lhv_kj_nm3", "wobbe_index_kj_nm3")
    @classmethod
    def check_finite(cls, v: float | None) -> float | None:
        if v is not None and not math.isfinite(v):
            raise ValueError("热值与沃泊指数必须为有限数值")
        return v


def _verify_secret(x_integration_secret: str | None) -> None:
    expected = get_settings().integration_secret
    if x_integration_secret != expected:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Bad integration secret")


@router.post("/fuel-update")
def fuel_update(
    payload: FuelUpdatePayload,
    x_integration_secret: str | None = Header(default=None, alias="X-Integration-Secret"),
    db: Session = Depends(get_db),
):
    _verify_secret(x_integration_secret)
    from app.services.fuel_cache import set_latest_fuel
    set_latest_fuel(payload.gas_source_code, payload.lhv_kj_nm3, payload.wobbe_index_kj_nm3)
    return {"status": "ok", "cached_source": payload.gas_source_code, "lhv": payload.lhv_kj_nm3}


@router.post("/fuel-lineage/preview")
def preview_fuel_lineage(
    payload: GasLineagePreviewRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    """只读核验 gas-metering-lineage/v1 血缘载荷（SHA-256 + 双单位 + 标况）并做 ISO 2314 / 联合循环情景试算。"""
    turbine = db.query(GasTurbine).filter(GasTurbine.code == payload.gas_turbine_code).first()
    if turbine is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"燃机 {payload.gas_turbine_code} 不存在")
    cc_unit = db.query(CombinedCycleUnit).filter(CombinedCycleUnit.gas_turbine_id == turbine.id).first()
    try:
        return verify_and_preview_gas_lineage(req=payload, turbine=turbine, cc_unit=cc_unit)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc


@router.get("/turbine-output")
def get_turbine_output(
    x_integration_secret: str | None = Header(default=None, alias="X-Integration-Secret"),
    db: Session = Depends(get_db),
) -> dict:
    """供 gas-fuel-metering 拉取各台燃机最新一次性能计算出力与热效率摘要。"""
    _verify_secret(x_integration_secret)
    turbines = db.query(GasTurbine).order_by(GasTurbine.code.asc()).all()
    items = []
    for gt in turbines:
        latest = (
            db.query(PerformanceCalculation)
            .filter(PerformanceCalculation.gas_turbine_id == gt.id)
            .order_by(PerformanceCalculation.calc_time.desc())
            .first()
        )
        items.append(
            {
                "gas_turbine_code": gt.code,
                "name": gt.name,
                "status": gt.status.value if hasattr(gt.status, "value") else str(gt.status),
                "rated_power_mw": gt.rated_power_mw,
                "latest_calc_time": latest.calc_time.isoformat() if latest else None,
                "measured_power_mw": latest.measured_power_mw if latest else None,
                "corrected_efficiency": latest.corrected_efficiency if latest else None,
                "cc_efficiency": latest.cc_efficiency if latest else None,
            }
        )
    return {"code": 200, "message": "ok", "data": {"turbines": items}}
