from typing import Annotated, Literal
from fastapi import APIRouter, Depends, Query
from app.database import get_engine
from app.schemas.bookings import (
    BookingRequest,
    BookingResponse,
    BookingDetail,
    BookingSummary,
    PaymentRequest,
    PaymentResponse,
    CancellationResponse,
)
from app.schemas.entities import Page, PositiveId
from app.errors import require
from app.repositories import bookings as repository

router = APIRouter(prefix="/bookings", tags=["bookings"])


@router.post("", response_model=BookingResponse, status_code=201)
def create(payload: BookingRequest, engine=Depends(get_engine)):
    with engine.begin() as conn:
        return BookingResponse.model_validate(
            repository.create(conn, payload.model_dump())
        )


@router.get("", response_model=Page[BookingSummary])
def listing(
    customer_id: PositiveId | None = None,
    flight_id: PositiveId | None = None,
    status: Literal["pending", "paid", "cancelled"] | None = None,
    direction: Literal["asc", "desc"] = "desc",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    engine=Depends(get_engine),
):
    with engine.connect() as conn:
        return repository.listing(
            conn, customer_id, flight_id, status, limit, offset, direction
        )


@router.get("/{booking_id}", response_model=BookingDetail)
def get(booking_id: PositiveId, engine=Depends(get_engine)):
    with engine.connect() as conn:
        return require(repository.detail(conn, booking_id))


@router.post("/{booking_id}/payment", response_model=PaymentResponse)
def pay(booking_id: PositiveId, payload: PaymentRequest, engine=Depends(get_engine)):
    with engine.begin() as conn:
        require(repository.exists(conn, booking_id))
        return PaymentResponse.model_validate(
            repository.pay(conn, booking_id, payload.payment_reference)
        )


@router.post("/{booking_id}/cancel", response_model=CancellationResponse)
def cancel(booking_id: PositiveId, engine=Depends(get_engine)):
    with engine.begin() as conn:
        require(repository.exists(conn, booking_id))
        return CancellationResponse.model_validate(repository.cancel(conn, booking_id))
