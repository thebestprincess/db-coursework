import os
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import URL, create_engine

from app.main import create_app
from tests.transactions.test_booking import module, reserve


@pytest.fixture
def payment_booking():
    with psycopg.connect("") as conn:
        payload, _, _ = module.seed(conn, "PAY-" + uuid4().hex[:12])
        booking_id = reserve(conn, payload)[0]
    return booking_id, payload


@pytest.fixture
def payment_client():
    engine = create_engine(
        URL.create(
            "postgresql+psycopg",
            username="flight_app",
            password=os.environ["APP_DB_PASSWORD"],
            host=os.environ["PGHOST"],
            port=int(os.environ.get("PGPORT", "5432")),
            database=os.environ["PGDATABASE"],
        )
    )
    try:
        with TestClient(create_app(engine)) as client:
            yield client
    finally:
        engine.dispose()
