from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.modules.health.schemas import HealthResponse
from app.modules.health.service import get_health_status

router = APIRouter(prefix="/health", tags=["Health"])


@router.get("", response_model=HealthResponse)
def read_health(db: Session = Depends(get_db)) -> HealthResponse:
    return get_health_status(db)
