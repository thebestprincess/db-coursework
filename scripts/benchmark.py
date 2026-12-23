import argparse
from datetime import date
import hashlib
import json
from pathlib import Path
import statistics

from sqlalchemy import text
from app.database import make_engine

ROOT = Path(__file__).resolve().parents[1]
TABLES = ("flights", "flight_seats", "bookings", "payments", "tickets", "refunds")
SETTINGS = ("shared_buffers", "work_mem", "effective_cache_size", "random_page_cost", "max_parallel_workers_per_gather", "jit")


def read_query(path):
    return (ROOT / path).read_text(encoding="utf-8").strip().rstrip(";")


def query_checksum(conn, query, params):
    rows = [dict(row) for row in conn.execute(text(query), params).mappings()]
    data = json.dumps(rows, default=str, sort_keys=True).encode()
    return {"row_count": len(rows), "sha256": hashlib.sha256(data).hexdigest()}


def measure_query(conn, query, params, repeats, write=False):
    explain = text("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query)
    plans = []
    for _ in range(repeats + 1):
        savepoint = conn.begin_nested() if write else None
        try:
            plan = conn.execute(explain, params).scalar_one()[0]
        finally:
            if savepoint is not None:
                savepoint.rollback()
        plans.append(plan)
    measured = plans[1:]
    return {
        "warmup_plan": plans[0],
        "plans": measured,
        "median_ms": statistics.median(plan["Execution Time"] for plan in measured),
        "median_shared_hits": statistics.median(plan["Plan"].get("Shared Hit Blocks", 0) for plan in measured),
        "median_shared_reads": statistics.median(plan["Plan"].get("Shared Read Blocks", 0) for plan in measured),
    }


def get_query_parameters(conn, date_from, date_to):
    query = """
        SELECT b.passenger_id
        FROM bookings b
        JOIN flights f ON f.id = b.flight_id
        WHERE f.departure_at >= (CAST(:date_from AS date)::timestamp AT TIME ZONE 'UTC')
          AND f.departure_at < ((CAST(:date_to AS date) + 1)::timestamp AT TIME ZONE 'UTC')
        GROUP BY b.passenger_id
        ORDER BY count(*) DESC, b.passenger_id
        LIMIT 1
    """
    params = {"date_from": date_from, "date_to": date_to}
    passenger_id = conn.execute(text(query), params).scalar_one_or_none()
    if passenger_id is None:
        raise ValueError("За выбранный период нет рейсов с бронированиями")

    booking_id, flight_id = conn.execute(
        text("SELECT id, flight_id FROM bookings ORDER BY id LIMIT 1")
    ).one()
    passenger_ids = conn.execute(text("SELECT id FROM passengers ORDER BY id LIMIT 2")).scalars().all()
    if len(passenger_ids) < 2:
        raise ValueError("Для замера обновлений нужны два пассажира")
    return {
        "date_from": date_from,
        "date_to": date_to,
        "passenger_id": passenger_id,
        "booking_id": booking_id,
        "flight_id": flight_id,
        "passenger_a": passenger_ids[0],
        "passenger_b": passenger_ids[1],
    }


def measure_reads(conn, queries, params, repeats):
    results = {}
    for name, query in queries.items():
        measurement = measure_query(conn, query, params, repeats)
        measurement.update(query_checksum(conn, query, params))
        measurement["sql"] = query
        results[name] = measurement
    return results


def measure_writes(conn, params, repeats):
    queries = {
        "insert_200_bookings": """
            INSERT INTO bookings (customer_id, flight_id, seat_id, passenger_id, price)
            SELECT DISTINCT ON (b.flight_id)
                b.customer_id,
                b.flight_id,
                b.seat_id,
                b.passenger_id,
                b.price
            FROM bookings b
            WHERE b.status = 'cancelled'
                AND NOT EXISTS (
                    SELECT 1
                    FROM bookings active
                    WHERE active.flight_id = b.flight_id
                        AND active.status IN ('pending', 'paid')
                        AND (active.seat_id = b.seat_id OR active.passenger_id = b.passenger_id)
                )
            ORDER BY b.flight_id, b.id
            LIMIT 200
        """,
        "update_200_cancelled_bookings": """
            UPDATE bookings
            SET passenger_id = CASE
                WHEN passenger_id = :passenger_a THEN :passenger_b
                ELSE :passenger_a
            END
            WHERE id IN (
                SELECT id FROM bookings WHERE status = 'cancelled' ORDER BY id LIMIT 200
            )
        """,
    }
    return {name: measure_query(conn, query, params, repeats, write=True) for name, query in queries.items()}


def compare_indexes(conn, params, repeats):
    booking_detail = """
        SELECT
            b.id,
            b.customer_id,
            b.flight_id,
            b.passenger_id,
            b.seat_id,
            b.status,
            b.created_at,
            b.price AS total_amount
        FROM bookings b
        WHERE b.id = :booking_id
    """
    bookings_by_flight = """
        SELECT
            id,
            customer_id,
            flight_id,
            status,
            created_at,
            price AS total_amount
        FROM bookings
        WHERE flight_id = :flight_id
        ORDER BY created_at DESC, id DESC
        LIMIT 20
    """
    queries = {
        "availability_baseline": read_query("scripts/baseline_availability.sql"),
        "availability": read_query("database/sql/reports/availability.sql"),
        "passenger_history": read_query("database/sql/reports/passenger-history.sql"),
        "booking_detail": booking_detail,
        "bookings_by_flight": bookings_by_flight,
    }
    index_queries = {
        "idx_bookings_flight_created": "CREATE INDEX idx_bookings_flight_created ON bookings (flight_id, created_at, id)",
        "idx_bookings_passenger": "CREATE INDEX idx_bookings_passenger ON bookings (passenger_id, flight_id)",
    }

    conn.execute(text("SET LOCAL statement_timeout = '120s'"))
    conn.execute(text("SET LOCAL lock_timeout = '5s'"))
    for name in index_queries:
        conn.execute(text(f"DROP INDEX IF EXISTS {name}"))

    before = measure_reads(conn, queries, params, repeats)
    savepoint = conn.begin_nested()
    try:
        for ddl in index_queries.values():
            conn.execute(text(ddl))
        after = measure_reads(conn, queries, params, repeats)
        sizes = {}
        for name in index_queries:
            sizes[name] = conn.scalar(text("SELECT pg_relation_size(CAST(:name AS regclass))"), {"name": name})
        writes_after = measure_writes(conn, params, repeats)
    finally:
        savepoint.rollback()

    writes_before = measure_writes(conn, params, repeats)
    for name in queries:
        if before[name]["sha256"] != after[name]["sha256"]:
            raise AssertionError(f"После создания индексов изменился результат запроса {name}")
    if before["availability_baseline"]["sha256"] != before["availability"]["sha256"]:
        raise AssertionError("Запросы доступности рейсов вернули разные результаты")

    return {
        "before": {"queries": before, "writes": writes_before},
        "after": {"queries": after, "writes": writes_after},
        "index_bytes": sizes,
    }


def save_results(result, output):
    repeats = result["repetitions"]
    total = sum(result["environment"]["counts"].values())
    output.mkdir(parents=True, exist_ok=True)
    data = json.dumps(result, default=str, ensure_ascii=False, indent=2)
    (output / "results.json").write_text(data + "\n", encoding="utf-8")
    lines = [
        "# Измерения PostgreSQL",
        "",
        f"Повторы: {repeats} после одного прогрева. Операционных строк: {total}.",
        "",
        "В каждой строке сравнивается один запрос без двух проверяемых индексов и с ними.",
        "Для сравнения версий SQL сопоставьте availability_baseline и availability в одном столбце.",
        "",
        "| Запрос или операция | Без индексов, мс | С индексами, мс | Ускорение | Строк результата |",
        "|---|---:|---:|---:|",
    ]
    for group in ("queries", "writes"):
        for name, before in result["before"][group].items():
            before_ms = before["median_ms"]
            after_ms = result["after"][group][name]["median_ms"]
            ratio = f"{before_ms / after_ms:.2f}" if after_ms else "—"
            lines.append(f"| {name} | {before_ms:.3f} | {after_ms:.3f} | {ratio} | {before.get('row_count', '—')} |")
    report = "\n".join(lines)
    (output / "measurements.md").write_text(report + "\n", encoding="utf-8")
    print(report)


def get_environment(conn):
    counts = {table: conn.scalar(text(f"SELECT count(*) FROM {table}")) for table in TABLES}
    total = sum(counts.values())
    if total < 100000:
        raise ValueError(f"Для замеров нужно не менее 100000 строк в рабочих таблицах. Сейчас {total}")
    return {
        "postgres": conn.scalar(text("SELECT version()")),
        "database": conn.scalar(text("SELECT current_database()")),
        "measured_at": conn.scalar(text("SELECT now()")),
        "counts": counts,
        "settings": {name: conn.scalar(text(f"SHOW {name}")) for name in SETTINGS},
    }


def run_benchmark(date_from, date_to, repeats, output):
    if date_from > date_to:
        raise ValueError("Дата окончания периода не может быть раньше даты начала")
    if repeats < 3:
        raise ValueError("Укажите не менее трёх повторов")
    engine = make_engine()
    try:
        with engine.connect() as conn:
            environment = get_environment(conn)
            params = get_query_parameters(conn, date_from, date_to)
            for table in (*TABLES, "passengers", "airports", "seats"):
                conn.execute(text(f"ANALYZE {table}"))
            conn.commit()
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as maintenance:
                maintenance.execute(text("VACUUM (ANALYZE) bookings"))
            try:
                result = compare_indexes(conn, params, repeats)
                for table, count in environment["counts"].items():
                    if conn.scalar(text(f"SELECT count(*) FROM {table}")) != count:
                        raise AssertionError(f"После замеров изменилось количество строк в таблице {table}")
            finally:
                conn.rollback()
    finally:
        engine.dispose()

    result["environment"] = environment
    result["parameters"] = params
    result["repetitions"] = repeats
    save_results(result, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Benchmark queries and index costs on a separate test database only")
    parser.add_argument("--date-from", type=date.fromisoformat, required=True)
    parser.add_argument("--date-to", type=date.fromisoformat, required=True)
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        run_benchmark(args.date_from, args.date_to, args.repeats, args.output)
    except ValueError as exc:
        parser.exit(1, f"Замеры отменены: {exc}\n")
