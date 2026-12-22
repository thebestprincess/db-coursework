from dataclasses import dataclass
from sqlalchemy import text
from app.schemas import entities as models


@dataclass(frozen=True)
class Resource:
    model: type
    columns: tuple[str, ...]
    search: tuple[str, ...]


# All SQL identifiers come from this server-owned registry, never from input.
RESOURCES = {
    "airports": Resource(models.Airport, ("code", "city"), ("code", "city")),
    "airlines": Resource(models.Airline, ("name",), ("name",)),
    "aircraft": Resource(
        models.Aircraft, ("registration", "airline_id"), ("registration",)
    ),
    "seats": Resource(models.Seat, ("aircraft_id", "number"), ("number",)),
    "flights": Resource(
        models.Flight,
        (
            "number",
            "aircraft_id",
            "origin_id",
            "destination_id",
            "departure_at",
            "arrival_at",
        ),
        ("number",),
    ),
    "customers": Resource(models.Customer, ("email",), ("email",)),
    "passengers": Resource(
        models.Passenger,
        ("full_name", "document_number"),
        ("full_name", "document_number"),
    ),
}


def fetch_one(conn, table, item_id):
    return (
        conn.execute(text(f"SELECT * FROM {table} WHERE id=:id"), {"id": item_id})
        .mappings()
        .first()
    )


def list_rows(conn, table, *, q, sort, direction, limit, offset, filters=None):
    resource = RESOURCES[table]
    assert sort in ("id", *resource.columns) and direction in ("asc", "desc")
    clauses, params = [], {"limit": limit, "offset": offset}
    if q:
        clauses.append(
            "(" + " OR ".join(f"{c} ILIKE :q" for c in resource.search) + ")"
        )
        params["q"] = (
            "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        )
    if filters:
        for field, value in filters.items():
            if value is None:
                continue
            if field in ("origin", "destination"):
                column = "origin_id" if field == "origin" else "destination_id"
                clauses.append(
                    f"{column}=(SELECT id FROM airports WHERE code=:{field})"
                )
            elif field == "departure_date":
                clauses.append(
                    "departure_at >= (CAST(:departure_date AS date)::timestamp AT TIME ZONE 'UTC') AND departure_at < ((CAST(:departure_date AS date)+1)::timestamp AT TIME ZONE 'UTC')"
                )
            else:
                assert field in resource.columns
                clauses.append(f"{field}=:{field}")
            params[field] = value
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    total = conn.execute(
        text(f"SELECT count(*) FROM {table}{where}"), params
    ).scalar_one()
    rows = (
        conn.execute(
            text(
                f"SELECT * FROM {table}{where} ORDER BY {sort} {direction}, id {direction} LIMIT :limit OFFSET :offset"
            ),
            params,
        )
        .mappings()
        .all()
    )
    return {"items": rows, "total": total, "limit": limit, "offset": offset}


def insert(conn, table, data):
    columns = RESOURCES[table].columns
    return (
        conn.execute(
            text(
                f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join(':' + c for c in columns)}) RETURNING *"
            ),
            data,
        )
        .mappings()
        .one()
    )


def update(conn, table, item_id, data):
    columns = RESOURCES[table].columns
    return (
        conn.execute(
            text(
                f"UPDATE {table} SET {', '.join(c + '=:' + c for c in columns)} WHERE id=:id RETURNING *"
            ),
            {**data, "id": item_id},
        )
        .mappings()
        .first()
    )


def delete(conn, table, item_id):
    return conn.execute(
        text(f"DELETE FROM {table} WHERE id=:id RETURNING id"), {"id": item_id}
    ).first()
