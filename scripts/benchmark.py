"""Compare real queries and index write costs on a separate performance database.

Candidate indexes and all measured writes are rolled back. Sequence values may
advance. ANALYZE refreshes statistics. Do not run against the live application DB.
"""

import argparse
from datetime import date
import hashlib
import json
from pathlib import Path
import statistics

from sqlalchemy import text
from app.database import make_engine

ROOT = Path(__file__).resolve().parents[1]
INDEXES = {
    "idx_booking_items_booking": "CREATE INDEX idx_booking_items_booking ON booking_items(booking_id)",
    "idx_booking_items_passenger": "CREATE INDEX idx_booking_items_passenger ON booking_items(passenger_id, booking_id)",
}
DETAIL = """SELECT b.*, COALESCE((SELECT sum(price) FROM booking_items WHERE booking_id=b.id),0) AS total_amount
FROM bookings b WHERE b.id=:booking_id"""
WRITES = {
    "insert_200_inactive_items": """INSERT INTO booking_items(booking_id,flight_id,seat_id,passenger_id,price,active)
        SELECT booking_id,flight_id,seat_id,passenger_id,price,false FROM booking_items
        WHERE NOT active ORDER BY id LIMIT 200""",
    "update_200_inactive_items": """UPDATE booking_items SET passenger_id = CASE WHEN passenger_id=:passenger_a THEN :passenger_b ELSE :passenger_a END
        WHERE id IN (SELECT id FROM booking_items WHERE NOT active ORDER BY id LIMIT 200)""",
}


def digest(conn, query, params):
    rows = [dict(r) for r in conn.execute(text(query), params).mappings()]
    return {
        "row_count": len(rows),
        "sha256": hashlib.sha256(
            json.dumps(rows, default=str, sort_keys=True).encode()
        ).hexdigest(),
    }


def measure(conn, query, params, repeats, write=False):
    plans = []
    for _ in range(repeats + 1):
        savepoint = conn.begin_nested() if write else None
        try:
            plan = conn.execute(
                text("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query), params
            ).scalar_one()[0]
        finally:
            if savepoint is not None:
                savepoint.rollback()
        plans.append(plan)
    measured = plans[
        1:
    ]  # First run warms caches; do not call this a cold-cache experiment.
    return {
        "warmup_plan": plans[0],
        "plans": measured,
        "median_ms": statistics.median(p["Execution Time"] for p in measured),
        "median_shared_hits": statistics.median(
            p["Plan"].get("Shared Hit Blocks", 0) for p in measured
        ),
        "median_shared_reads": statistics.median(
            p["Plan"].get("Shared Read Blocks", 0) for p in measured
        ),
    }


def run(date_from, date_to, repeats, output):
    if date_from > date_to or repeats < 3:
        raise ValueError("Use a valid period and at least 3 measured repetitions")
    engine = make_engine()
    result = {}
    try:
        with engine.connect() as conn:
            tables = (
                "flights",
                "flight_seats",
                "bookings",
                "booking_items",
                "payments",
                "tickets",
                "refunds",
            )
            counts = {
                t: conn.execute(text(f"SELECT count(*) FROM {t}")).scalar_one()
                for t in tables
            }
            if sum(counts.values()) < 100000:
                raise ValueError(
                    "Need at least 100000 operational rows in the performance DB"
                )
            result["environment"] = {
                "postgres": conn.execute(text("SELECT version()")).scalar_one(),
                "database": conn.execute(
                    text("SELECT current_database()")
                ).scalar_one(),
                "measured_at": conn.execute(text("SELECT now()")).scalar_one(),
                "counts": counts,
                "settings": {
                    k: conn.execute(text("SHOW " + k)).scalar_one()
                    for k in [
                        "shared_buffers",
                        "work_mem",
                        "effective_cache_size",
                        "random_page_cost",
                        "max_parallel_workers_per_gather",
                        "jit",
                    ]
                },
            }
            passenger = conn.execute(
                text(
                    """SELECT bi.passenger_id FROM booking_items bi JOIN flights f ON f.id=bi.flight_id
                    WHERE f.departure_at >= (CAST(:date_from AS date)::timestamp AT TIME ZONE 'UTC')
                      AND f.departure_at < ((CAST(:date_to AS date)+1)::timestamp AT TIME ZONE 'UTC')
                    GROUP BY bi.passenger_id ORDER BY count(*) DESC, bi.passenger_id LIMIT 1"""
                ),
                {"date_from": date_from, "date_to": date_to},
            ).scalar_one()
            booking = conn.execute(text("SELECT min(id) FROM bookings")).scalar_one()
            people = (
                conn.execute(text("SELECT id FROM passengers ORDER BY id LIMIT 2"))
                .scalars()
                .all()
            )
            params = dict(
                date_from=date_from,
                date_to=date_to,
                passenger_id=passenger,
                booking_id=booking,
                passenger_a=people[0],
                passenger_b=people[1],
            )
            result["parameters"] = params
            result["repetitions"] = repeats
            for table in (*tables, "passengers", "airports", "seats"):
                conn.execute(text("ANALYZE " + table))
            conn.commit()
            # Remove dead tuples from any previous rollback-only write measurements.
            with engine.connect().execution_options(
                isolation_level="AUTOCOMMIT"
            ) as maintenance:
                maintenance.execute(text("VACUUM (ANALYZE) booking_items"))
            # Transactional DDL restores the exact original candidate-index state.
            transaction = conn.begin()
            try:
                conn.execute(text("SET LOCAL statement_timeout='120s'"))
                conn.execute(text("SET LOCAL lock_timeout='5s'"))
                for name in INDEXES:
                    conn.execute(text("DROP INDEX IF EXISTS " + name))
                history = (
                    (ROOT / "database/sql/reports/passenger-history.sql")
                    .read_text()
                    .strip()
                    .rstrip(";")
                )
                before_queries = {
                    "availability": (
                        ROOT / "scripts/baseline_availability.sql"
                    )
                    .read_text()
                    .strip()
                    .rstrip(";"),
                    "passenger_history": history,
                    "booking_detail": DETAIL,
                }
                after_queries = {
                    **before_queries,
                    "availability": (ROOT / "database/sql/reports/availability.sql")
                    .read_text()
                    .strip()
                    .rstrip(";"),
                }
                for phase, queries in [
                    ("before", before_queries),
                    ("after", after_queries),
                ]:
                    if phase == "after":
                        for ddl in INDEXES.values():
                            conn.execute(text(ddl))
                        conn.execute(text("ANALYZE booking_items"))
                    result[phase] = {"queries": {}, "writes": {}}
                    for name, query in queries.items():
                        measured = measure(conn, query, params, repeats)
                        measured.update(digest(conn, query, params))
                        measured["sql"] = query
                        result[phase]["queries"][name] = measured
                result["index_bytes"] = {
                    name: conn.execute(
                        text("SELECT pg_relation_size(CAST(:name AS regclass))"),
                        {"name": name},
                    ).scalar_one()
                    for name in INDEXES
                }
                for name in before_queries:
                    before, after = (
                        result["before"]["queries"][name],
                        result["after"]["queries"][name],
                    )
                    if (before["row_count"], before["sha256"]) != (
                        after["row_count"],
                        after["sha256"],
                    ):
                        raise AssertionError("Optimization changed results: " + name)
                # Measure writes only AFTER both read phases, so rolled-back inserts
                # cannot bloat the table between the read comparisons.
                for name in INDEXES:
                    conn.execute(text("DROP INDEX " + name))
                for phase in ("before", "after"):
                    if phase == "after":
                        for ddl in INDEXES.values():
                            conn.execute(text(ddl))
                    for name, query in WRITES.items():
                        result[phase]["writes"][name] = measure(
                            conn, query, params, repeats, write=True
                        )
                if any(
                    conn.execute(text(f"SELECT count(*) FROM {t}")).scalar_one()
                    != count
                    for t, count in counts.items()
                ):
                    raise AssertionError(
                        "Write measurements changed committed row counts"
                    )
            finally:
                transaction.rollback()
    finally:
        engine.dispose()
    output.mkdir(parents=True, exist_ok=True)
    (output / "results.json").write_text(
        json.dumps(result, default=str, ensure_ascii=False, indent=2) + "\n"
    )
    lines = [
        "# Измерения PostgreSQL",
        "",
        f"Повторы: {repeats} после одного прогрева. Операционных строк: {sum(counts.values())}.",
        "",
        "| Запрос / операция | До, мс | После, мс | До / после | Строк результата |",
        "|---|---:|---:|---:|---:|",
    ]
    for group in ["queries", "writes"]:
        for name, before in result["before"][group].items():
            after = result["after"][group][name]
            ratio = (
                before["median_ms"] / after["median_ms"] if after["median_ms"] else 0
            )
            lines.append(
                f"| {name} | {before['median_ms']:.3f} | {after['median_ms']:.3f} | {ratio:.2f} | {before.get('row_count', '—')} |"
            )
    (output / "measurements.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date-from", type=date.fromisoformat, required=True)
    parser.add_argument("--date-to", type=date.fromisoformat, required=True)
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.date_from, args.date_to, args.repeats, args.output)
