from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.modules.license import service
from app.modules.license.schemas import (
    LicensePlansResponse,
    LicenseRequestIn,
    LicenseStatusOut,
    LicenseUsageTodayOut,
)

router = APIRouter(prefix="/license", tags=["license"])


@router.get("/status", response_model=LicenseStatusOut)
async def get_license_status(
    force: bool = Query(default=False, description="Bỏ qua cache và kiểm tra trực tiếp từ máy chủ bản quyền"),
    db: Session = Depends(get_db),
) -> LicenseStatusOut:
    return await service.get_license_status(db, force_refresh=force)


@router.get("/plans", response_model=LicensePlansResponse)
async def get_license_plans() -> LicensePlansResponse:
    return await service.list_license_plans()


@router.get("/usage/today", response_model=LicenseUsageTodayOut)
def get_license_usage_today(db: Session = Depends(get_db)) -> LicenseUsageTodayOut:
    return service.get_today_usage_out(db)


@router.post("/request", response_model=LicenseStatusOut)
async def request_license_activation(
    payload: LicenseRequestIn,
    db: Session = Depends(get_db),
) -> LicenseStatusOut:
    return await service.submit_activation_request(db, payload)
