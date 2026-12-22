from datetime import date
from decimal import Decimal
from typing import Annotated, Any
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from app import reports
from app.errors import DomainError
from app.database import get_engine
from app.schemas.entities import PositiveId

router = APIRouter(prefix="/reports", tags=["reports"])


class ReportResult(BaseModel):
    items: list[dict[str, Any]]
    limit: int
    offset: int


@router.get("")
def catalog():
    return reports.catalog()


@router.get("/{name}", response_model=ReportResult)
def run(
    name: str,
    date_from: date,
    date_to: date,
    passenger_id: PositiveId | None = None,
    min_revenue: Annotated[
        Decimal, Query(ge=0, max_digits=12, decimal_places=2)
    ] = Decimal("0"),
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    engine=Depends(get_engine),
):
    if date_to < date_from:
        raise DomainError(422, "invalid_period", "Конец периода раньше начала")
    if name == "passenger-history" and passenger_id is None:
        raise DomainError(422, "passenger_required", "Укажите passenger_id")
    return reports.run(
        engine,
        name,
        dict(
            date_from=date_from,
            date_to=date_to,
            passenger_id=passenger_id,
            min_revenue=min_revenue,
            limit=limit,
            offset=offset,
        ),
    )
