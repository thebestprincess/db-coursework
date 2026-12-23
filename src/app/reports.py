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


def list_reports():
    return [
        {"id": name, "title": title, "available": (REPORT_DIR / f"{name}.sql").is_file()}
        for name, title in REPORTS.items()
    ]


def execute_report(engine, name, parameters):
    if name not in REPORTS:
        raise DomainError(404, "not_found", "Отчёт не найден")
    path = REPORT_DIR / f"{name}.sql"
    if not path.is_file():
        raise DomainError(503, "report_unavailable", f"Не найден файл запроса {name}.sql")
    sql = path.read_text(encoding="utf-8").strip().rstrip(";")
    query = text(f"SELECT * FROM ({sql}) AS report LIMIT :limit OFFSET :offset")

    with engine.begin() as conn:
        conn.execute(text("SET TRANSACTION READ ONLY"))
        conn.execute(text("SET LOCAL statement_timeout = '15s'"))
        items = [dict(row) for row in conn.execute(query, parameters).mappings()]
    return {"items": items, "limit": parameters["limit"], "offset": parameters["offset"]}
