from datetime import date
from typing import Annotated, Literal
from fastapi import APIRouter, Depends, Query, Response
from pydantic import create_model
from app.database import get_engine
from app.repositories import catalog
from app.schemas.entities import Page, PositiveId
from app.errors import require

router = APIRouter()

def register(table, resource):
    model = resource.model
    output = create_model(
        model.__name__ + "Out",
        id=(int, ...),
        **{name: (field.annotation, ...) for name, field in model.model_fields.items()},
    )
    sort_type = Literal[tuple(("id", *resource.columns))]

    def create(payload: model, engine=Depends(get_engine)):
        with engine.begin() as conn:
            return dict(catalog.insert(conn, table, payload.model_dump()))

    def get(item_id: PositiveId, engine=Depends(get_engine)):
        with engine.connect() as conn:
            return dict(require(catalog.fetch_one(conn, table, item_id)))

    def replace(item_id: PositiveId, payload: model, engine=Depends(get_engine)):
        with engine.begin() as conn:
            return dict(
                require(catalog.update(conn, table, item_id, payload.model_dump()))
            )

    def remove(item_id: PositiveId, engine=Depends(get_engine)):
        with engine.begin() as conn:
            require(catalog.delete(conn, table, item_id))
        return Response(status_code=204)

    def listing(
        q: Annotated[str | None, Query(max_length=200)] = None,
        sort: sort_type = "id",
        direction: Literal["asc", "desc"] = "asc",
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
        engine=Depends(get_engine),
    ):
        with engine.connect() as conn:
            return catalog.list_rows(
                conn,
                table,
                q=q,
                sort=sort,
                direction=direction,
                limit=limit,
                offset=offset,
            )

    def flight_listing(
        departure: Annotated[str | None, Query(pattern=r"^[A-Z]{3}$")] = None,
        destination: Annotated[str | None, Query(pattern=r"^[A-Z]{3}$")] = None,
        departure_date: date | None = None,
        q: Annotated[str | None, Query(max_length=200)] = None,
        sort: sort_type = "departure_at",
        direction: Literal["asc", "desc"] = "asc",
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
        engine=Depends(get_engine),
    ):
        with engine.connect() as conn:
            return catalog.list_rows(
                conn,
                table,
                q=q,
                sort=sort,
                direction=direction,
                limit=limit,
                offset=offset,
                filters={
                    "departure": departure,
                    "destination": destination,
                    "departure_date": departure_date,
                },
            )

    base = "/" + table
    for suffix, endpoint, methods, response_model, status in [
        ("", create, ["POST"], output, 201),
        (
            "",
            flight_listing if table == "flights" else listing,
            ["GET"],
            Page[output],
            200,
        ),
        ("/{item_id}", get, ["GET"], output, 200),
        ("/{item_id}", replace, ["PUT"], output, 200),
        ("/{item_id}", remove, ["DELETE"], None, 204),
    ]:
        router.add_api_route(
            base + suffix,
            endpoint,
            methods=methods,
            response_model=response_model,
            status_code=status,
            tags=[table],
            name=f"{methods[0].lower()}_{table}" + ("_item" if suffix else ""),
        )


for table, resource in catalog.RESOURCES.items():
    register(table, resource)
