"""Validate and import an entire UTF-8 CSV of flights in one transaction."""

import argparse
import csv
import json
from pathlib import Path

import psycopg
from pydantic import ValidationError

from app.schemas.entities import Flight

COLUMNS = (
    "number",
    "aircraft_id",
    "departure_id",
    "destination_id",
    "departure_at",
    "arrival_at",
)


class ImportFailure(ValueError):
    def __init__(self, errors):
        self.errors = errors
        super().__init__("Пакет не загружен")


def import_flights(conn, path):
    errors, rows = [], []
    with Path(path).open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if (
            reader.fieldnames is None
            or len(reader.fieldnames) != len(COLUMNS)
            or set(reader.fieldnames) != set(COLUMNS)
        ):
            raise ImportFailure(
                [
                    {
                        "line": 1,
                        "field": "header",
                        "message": "Ожидаются колонки: " + ",".join(COLUMNS),
                    }
                ]
            )
        seen = set()
        for raw in reader:
            line = reader.line_num
            try:
                item = Flight.model_validate(raw)
            except ValidationError as exc:
                errors.extend(
                    {
                        "line": line,
                        "field": ".".join(map(str, e["loc"])),
                        "message": e["msg"],
                    }
                    for e in exc.errors()
                )
                continue
            key = (item.number, item.departure_at)
            if key in seen:
                errors.append(
                    {
                        "line": line,
                        "field": "number,departure_at",
                        "message": "Повтор рейса внутри файла",
                    }
                )
            seen.add(key)
            rows.append((line, item))
    if errors:
        raise ImportFailure(errors)
    if not rows:
        raise ImportFailure(
            [{"line": 2, "field": "file", "message": "Файл не содержит рейсов"}]
        )
    with conn.transaction():
        for line, item in rows:
            try:
                conn.execute(
                    "INSERT INTO flights(number,aircraft_id,departure_id,destination_id,departure_at,arrival_at) VALUES (%s,%s,%s,%s,%s,%s)",
                    tuple(getattr(item, c) for c in COLUMNS),
                )
            except psycopg.Error as exc:
                message = {
                    "23503": "Не найден самолёт или аэропорт",
                    "23505": "Рейс уже существует",
                    "23514": "Нарушено ограничение рейса",
                }.get(exc.sqlstate, "Ошибка БД: " + str(exc.sqlstate))
                raise ImportFailure(
                    [{"line": line, "field": "database", "message": message}]
                ) from exc
    return {"imported": len(rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        with psycopg.connect("") as conn:
            result = import_flights(conn, args.file)
        print(json.dumps(result, ensure_ascii=False))
    except ImportFailure as exc:
        print(
            json.dumps(
                {"imported": 0, "errors": exc.errors}, ensure_ascii=False, indent=2
            )
        )
        raise SystemExit(1) from None
    except (OSError, UnicodeError, csv.Error, psycopg.Error) as exc:
        parser.exit(1, f"Импорт не выполнен: {type(exc).__name__}\n")


if __name__ == "__main__":
    main()
