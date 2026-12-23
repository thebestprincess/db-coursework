"""Validate and import flights from CSV in one transaction"""

import argparse
import csv
import json
from pathlib import Path

import psycopg
from pydantic import ValidationError

from app.schemas.entities import Flight

COLUMNS = ("number", "aircraft_id", "departure_id", "destination_id", "departure_at", "arrival_at")


class ImportFailure(ValueError):
    def __init__(self, errors):
        self.errors = errors
        first = errors[0]
        super().__init__(f"Строка {first['line']}, {first['field']}: {first['message']}")


def read_flights(path):
    errors = []
    rows = []
    with Path(path).open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if sorted(reader.fieldnames or []) != sorted(COLUMNS):
            raise ImportFailure([{"line": 1, "field": "header", "message": "Ожидаются колонки: " + ",".join(COLUMNS)}])
        seen = set()
        for raw in reader:
            line = reader.line_num
            try:
                flight = Flight.model_validate(raw)
            except ValidationError as exc:
                errors.extend(
                    {"line": line, "field": ".".join(map(str, error["loc"])), "message": error["msg"]}
                    for error in exc.errors()
                )
                continue
            key = (flight.number, flight.departure_at)
            if key in seen:
                message = "Рейс с таким номером и временем вылета уже есть в файле"
                errors.append({"line": line, "field": "number,departure_at", "message": message})
            seen.add(key)
            rows.append((line, flight))
    if errors:
        raise ImportFailure(errors)
    if not rows:
        raise ImportFailure([{"line": 2, "field": "file", "message": "Файл не содержит рейсов"}])
    return rows


def import_flights(conn, path):
    rows = read_flights(path)
    insert_flight = """
        INSERT INTO flights (number, aircraft_id, departure_id, destination_id, departure_at, arrival_at)
        VALUES (%s, %s, %s, %s, %s, %s)
    """
    with conn.transaction():
        for line, flight in rows:
            try:
                values = tuple(getattr(flight, column) for column in COLUMNS)
                conn.execute(insert_flight, values)
            except psycopg.Error as exc:
                if not exc.sqlstate:
                    raise
                message = {
                    "23503": "Не найден самолёт или аэропорт",
                    "23505": "Рейс уже существует",
                    "23514": "Нарушено ограничение рейса",
                }.get(exc.sqlstate, f"Ошибка записи рейса (SQLSTATE {exc.sqlstate})")
                raise ImportFailure([{"line": line, "field": "database", "message": message}]) from exc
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
        print(json.dumps({"imported": 0, "errors": exc.errors}, ensure_ascii=False, indent=2))
        raise SystemExit(1) from None
    except FileNotFoundError:
        parser.exit(1, f"Файл не найден: {args.file}\n")
    except OSError:
        parser.exit(1, f"Не удалось прочитать файл: {args.file}\n")
    except UnicodeError:
        parser.exit(1, "Сохраните файл CSV в кодировке UTF-8\n")
    except csv.Error:
        parser.exit(1, "Не удалось разобрать CSV. Проверьте разделители и кавычки\n")
    except psycopg.Error as exc:
        reason = f"Ошибка базы данных (SQLSTATE {exc.sqlstate})" if exc.sqlstate else "Ошибка базы данных"
        if isinstance(exc, psycopg.OperationalError) and not exc.sqlstate:
            reason = "Проверьте подключение к базе данных"
        parser.exit(1, f"Импорт отменён: {reason}\n")


if __name__ == "__main__":
    main()
