"""Boundary for participant 3: fixed read-only SQL files with named parameters."""

from pathlib import Path
from sqlalchemy import text
from app.errors import DomainError

REPORT_DIR = Path(__file__).resolve().parents[2] / "database/sql/reports"
REPORTS = {
    "availability": "Доступность и цены рейсов",
    "occupancy": "Заполняемость рейсов",
    "passenger-history": "История бронирований пассажира",
    "unsold-flights": "Рейсы без продаж",
    "revenue-threshold": "Направления с выручкой выше порога",
    "cancellations": "Отмены и возвраты",
    "monthly-revenue": "Динамика выручки по месяцам",
    "route-ranking": "Рейтинг направлений",
}


def catalog():
    return [
        {
            "id": key,
            "title": title,
            "available": (REPORT_DIR / (key + ".sql")).is_file(),
        }
        for key, title in REPORTS.items()
    ]


def run(engine, name, parameters):
    if name not in REPORTS:
        raise DomainError(404, "not_found", "Отчёт не найден")
    path = REPORT_DIR / (name + ".sql")
    if not path.is_file():
        raise DomainError(503, "report_unavailable", "SQL отчёта ещё не установлен")
    # Files are trusted repository code, never provided by an HTTP client.
    query = path.read_text(encoding="utf-8").strip().rstrip(";")
    with engine.begin() as conn:
        conn.execute(text("SET TRANSACTION READ ONLY"))
        conn.execute(text("SET LOCAL statement_timeout = '15s'"))
        rows = (
            conn.execute(
                text(f"SELECT * FROM ({query}) AS report LIMIT :limit OFFSET :offset"),
                parameters,
            )
            .mappings()
            .all()
        )
        return dict(
            items=[dict(row) for row in rows],
            limit=parameters["limit"],
            offset=parameters["offset"],
        )
