from decimal import Decimal
from typing import Annotated
from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel
from app.database import get_engine
from app.repositories import flight_seats, catalog
from app.schemas.entities import FlightSeat, SeatPrice, PositiveId, Page
from app.errors import require

router = APIRouter(prefix="/flights/{flight_id}/seats", tags=["flight seats"])


class Inventory(BaseModel):
    seat_id: int
    number: str
    price: Decimal
    available: bool


class Assignment(BaseModel):
    flight_id: int
    seat_id: int
    aircraft_id: int
    price: Decimal


@router.get("", response_model=Page[Inventory])
def listing(
    flight_id: PositiveId,
    available: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    engine=Depends(get_engine),
):
    with engine.connect() as conn:
        require(catalog.fetch_one(conn, "flights", flight_id))
        return flight_seats.listing(conn, flight_id, available, limit, offset)


@router.post("", response_model=Assignment, status_code=201)
def create(flight_id: PositiveId, payload: FlightSeat, engine=Depends(get_engine)):
    with engine.begin() as conn:
        return dict(
            require(
                flight_seats.insert(conn, flight_id, payload.seat_id, payload.price)
            )
        )


@router.put("/{seat_id}", response_model=Assignment)
def update(
    flight_id: PositiveId,
    seat_id: PositiveId,
    payload: SeatPrice,
    engine=Depends(get_engine),
):
    with engine.begin() as conn:
        return dict(
            require(flight_seats.update(conn, flight_id, seat_id, payload.price))
        )


@router.delete("/{seat_id}", status_code=204)
def delete(flight_id: PositiveId, seat_id: PositiveId, engine=Depends(get_engine)):
    with engine.begin() as conn:
        require(flight_seats.delete(conn, flight_id, seat_id))
    return Response(status_code=204)
