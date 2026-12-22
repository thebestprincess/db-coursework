from datetime import datetime
from decimal import Decimal
from typing import Annotated, Generic, TypeVar
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PositiveId = Annotated[int, Field(gt=0)]
Name = Annotated[str, Field(min_length=1, max_length=200)]
Money = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]

class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

class Airport(Input):
    code: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    city: Annotated[str, Field(min_length=1, max_length=100)]

class Airline(Input):
    name: Name

class Aircraft(Input):
    registration: Annotated[str, Field(min_length=1, max_length=30)]
    airline_id: PositiveId

class Seat(Input):
    aircraft_id: PositiveId
    number: Annotated[str, Field(min_length=1, max_length=10)]

class Flight(Input):
    number: Annotated[str, Field(min_length=1, max_length=20)]
    aircraft_id: PositiveId
    departure_id: PositiveId
    destination_id: PositiveId
    departure_at: datetime
    arrival_at: datetime

    @field_validator("departure_at", "arrival_at")
    @classmethod
    def timezone_required(cls, value):
        if value.utcoffset() is None:
            raise ValueError("Укажите часовой пояс, например +03:00")
        return value

    @model_validator(mode="after")
    def valid_route(self):
        if self.departure_id == self.destination_id:
            raise ValueError("Аэропорты должны различаться")
        if self.arrival_at <= self.departure_at:
            raise ValueError("Прибытие должно быть позже вылета")
        return self

class Customer(Input):
    email: Annotated[
        str, Field(min_length=3, max_length=100, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    ]

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value):
        return value.lower()

class Passenger(Input):
    full_name: Annotated[str, Field(min_length=1, max_length=100)]
    document_number: Annotated[str, Field(min_length=1, max_length=50)]

class FlightSeat(Input):
    seat_id: PositiveId
    price: Money

class SeatPrice(Input):
    price: Money

T = TypeVar("T")
class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int
