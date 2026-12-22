import logging
from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError, TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException

logger = logging.getLogger(__name__)


class DomainError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message


def require(row):
    if row is None:
        raise DomainError(404, "not_found", "Запись не найдена")
    return row


def response(status, code, message, details=None):
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "details": details}},
    )


def install_handlers(app):
    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError):
        return response(exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Do not echo request bodies or passenger documents in errors.
        details = [
            {"field": ".".join(map(str, e["loc"])), "message": e["msg"]}
            for e in exc.errors()
        ]
        return response(422, "validation_error", "Проверьте входные данные", details)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return response(exc.status_code, "http_error", str(exc.detail))

    @app.exception_handler(PoolTimeoutError)
    async def pool_timeout(request: Request, exc: PoolTimeoutError):
        return response(503, "database_unavailable", "Нет свободного подключения к БД")

    @app.exception_handler(DBAPIError)
    async def database_error(request: Request, exc: DBAPIError):
        code = getattr(exc.orig, "sqlstate", None)
        errors = {
            "23505": (
                409,
                "conflict",
                "Запись уже существует, место или пассажир уже забронированы",
            ),
            "23503": (
                409,
                "related_record",
                "Связанная запись отсутствует или используется другими данными",
            ),
            "23514": (
                422,
                "constraint_violation",
                "Операция нарушает ограничение данных",
            ),
            "23502": (422, "required_value", "Не заполнено обязательное поле"),
            "P0002": (422, "unavailable", "Рейс, место или операция недоступны"),
            "P0001": (409, "invalid_state", "Операция недопустима в текущем состоянии"),
            "40001": (
                409,
                "transaction_conflict",
                "Конфликт транзакций. Повторите операцию",
            ),
            "40P01": (
                409,
                "transaction_conflict",
                "Конфликт транзакций. Повторите операцию",
            ),
            "55P03": (409, "resource_busy", "Ресурс занят. Повторите операцию"),
            "42883": (
                503,
                "dependency_unavailable",
                "Не установлена необходимая функция БД",
            ),
            "42P01": (
                503,
                "dependency_unavailable",
                "Не установлен необходимый объект БД",
            ),
        }
        if code in errors:
            return response(*errors[code])
        if code is None or (code and code.startswith("08")) or code == "57014":
            return response(
                503, "database_unavailable", "База данных временно недоступна"
            )
        # Log only SQLSTATE, never SQL parameters or connection credentials.
        logger.error("Database request failed; SQLSTATE=%s", code)
        return response(500, "database_error", "Ошибка обработки данных")

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        logger.error("Unhandled request failure: %s", type(exc).__name__)
        return response(500, "internal_error", "Внутренняя ошибка сервера")
