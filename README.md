# Бронирование авиабилетов

Python, FastAPI, PostgreSQL 17. Три сценария: бронирование места, оплата
с выпуском билета, отмена с возвратом. Интерфейс — Swagger, отдельный сайт не нужен.

## Запуск

Нужны Docker и Docker Compose. Все команды выполняются из корня проекта.
Если `.env` уже есть, сохраните его. На новом компьютере создайте файл:

```bash
python3 - <<'PY'
from pathlib import Path
import secrets
with Path('.env').open('x') as f:
    f.write('DB_PASSWORD=' + secrets.token_hex(24) + '\n')
    f.write('APP_DB_PASSWORD=' + secrets.token_hex(24) + '\n')
Path('.env').chmod(0o600)
PY
```

```bash
docker compose up --build -d --wait api
docker compose run --build --rm seed
docker compose exec api python scripts/demo.py --full
```

Swagger: http://localhost:8000/docs. Проверка БД: http://localhost:8000/health.
Миграции и настройка ограниченной роли приложения выполняются автоматически.
`seed` создаёт маленький DEMO-рейс; полный демонстрационный скрипт бронирует,
оплачивает и отменяет место. Повторное наполнение не переносит дату старого рейса:
если он уже вылетел, создайте новый будущий рейс и места через Swagger.

```bash
docker compose logs --tail=100 api migrate db
docker compose down
```

Остановка сохраняет данные. `down -v` удаляет базу.

## Тесты

Тесты работают с отдельной БД; основной API останавливать не нужно.

```bash
docker compose --project-name flight-coursework-check run --build --rm test
docker compose --project-name flight-coursework-check down
```

Проверяются CRUD, ограничения, оплата и отмена, полный откат, конкурентные
подключения, аналитика с известными результатами, миграции и импорт.
После упрощения структуры: 69 тестов прошли в Docker Compose на PostgreSQL 17.

## Данные и отчёты

Генератор требует пустую БД и создаёт минимум 1000 операционных записей.
Используйте отдельный Compose-проект; повторное наполнение непустой БД отклоняется.

```bash
docker compose -p flight-data run --build --rm seed python scripts/generate_data.py --scale demo --seed 42 --base-date 2027-01-01
docker compose -p flight-data down
```

Восемь отчётов доступны через `/reports` в Swagger. Для месячного отчёта
после изменения платежей и возвратов обновите снимок:

```bash
docker compose run --rm migrate python scripts/refresh_reports.py
```

Пакетный импорт рейсов (идентификаторы самолёта и аэропортов должны существовать):

```bash
docker compose run --rm migrate python scripts/import_flights.py data/samples/flights.csv
```

## Производительность

Отдельный набор минимум 100 000 записей. Генерацию выполняют один раз на пустой БД.
Измерения запускайте без параллельных запросов к этой БД.

```bash
docker compose -p flight-performance run --build --rm seed python scripts/generate_data.py --scale performance --seed 42 --base-date 2027-01-01
docker compose -p flight-performance run --rm -v "$PWD/benchmark-results:/results" migrate python scripts/benchmark.py --date-from 2027-01-01 --date-to 2027-01-31 --output /results
docker compose -p flight-performance down
```

В `benchmark-results/` появятся планы EXPLAIN (ANALYZE, BUFFERS), параметры
измерений и таблица до/после для трёх запросов и стоимости записи.
Скрипт временно убирает и создаёт два исследуемых индекса, затем откатывает
изменения данных и индексов. Статистика обновляется, значения последовательностей
могут увеличиваться. Использовать только отдельную БД для измерений.

## Структура

- `src/app/api/` — HTTP-обработчики и границы транзакций.
- `src/app/repositories/` — SQL для CRUD и вызовы бизнес-функций БД.
- `src/app/schemas/` — проверка входных данных и форматы ответов.
- `src/app/database.py`, `errors.py`, `reports.py`, `main.py` — соединение,
  обработка ошибок, выполнение отчётов и сборка приложения.
- `database/migrations/` — схема, ограничения, функции, триггеры, аудит и индексы.
- `database/sql/reports/` — восемь аналитических запросов.
- `scripts/` — настройка роли, наполнение, импорт, демонстрация и измерения.
- `tests/` — автоматические проверки.

Бизнес-правила защищает PostgreSQL. Python проверяет формат запросов и управляет
транзакциями: `engine.begin()` фиксирует успех и откатывает ошибку. Ответ операции
проверяется до фиксации транзакции. Имена сортируемых колонок берутся из разрешённого
списка, значения SQL передаются параметрами. Пароли хранятся в локальном `.env`.

Для полной сдачи по ТЗ ещё нужны ER-диаграмма, обоснование модели и фактический
вклад участников. Индивидуальная записка указана в ТЗ; по договорённости с автором
проекта здесь не подготавливается.
