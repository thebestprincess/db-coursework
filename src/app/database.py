import os

from fastapi import Request

from sqlalchemy import URL, create_engine


def make_engine():
    return create_engine(
        URL.create(
            "postgresql+psycopg",
            username=os.environ["PGUSER"],
            password=os.environ["PGPASSWORD"],
            host=os.environ.get("PGHOST", "localhost"),
            port=int(os.environ.get("PGPORT", "5432")),
            database=os.environ.get("PGDATABASE", "flights"),
        ),
        pool_pre_ping=True,
        pool_timeout=5,
        connect_args={"connect_timeout": 5},
    )


def get_engine(request: Request):
    return request.app.state.engine
