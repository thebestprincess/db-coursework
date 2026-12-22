from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from pydantic import BaseModel, Field
from app.schemas.entities import Input, PositiveId


class BookingRequest(Input):
    customer_id: PositiveId
    flight_id: PositiveId
    passenger_id: PositiveId
    seat_id: PositiveId


class BookingResponse(BaseModel):
    booking_id: int
    status: Literal["pending", "paid", "cancelled"]
    total_amount: Decimal


class PaymentRequest(Input):
    payment_reference: Annotated[str, Field(min_length=1, max_length=100)]


class PaymentResponse(BaseModel):
    payment_id: int
    ticket_ids: list[int]


class CancellationResponse(BaseModel):
    status: Literal["cancelled"]
    refund_id: int | None


class BookingSummary(BaseModel):
    id: int
    customer_id: int
    flight_id: int
    status: Literal["pending", "paid", "cancelled"]
    created_at: datetime
    total_amount: Decimal


class BookingItem(BaseModel):
    id: int
    passenger_id: int
    seat_id: int
    price: Decimal
    active: bool


class BookingDetail(BookingSummary):
    items: list[BookingItem]
