from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from sqlalchemy import text
from app.api import bookings, catalog, flight_seats, reports
from app.errors import install_handlers
from app.database import make_engine
from app.schemas.errors import ErrorEnvelope


def create_app(engine=None):
    @asynccontextmanager
    async def lifespan(application):
        application.state.engine = engine if engine is not None else make_engine()
        try:
            yield
        finally:
            if engine is None:
                application.state.engine.dispose()

    application = FastAPI(
        title="Сервис бронирования авиабилетов",
        version="0.2.0",
        responses={
            status: {"model": ErrorEnvelope} for status in (404, 409, 422, 500, 503)
        },
        lifespan=lifespan,
        description="Учебный локальный API. Даты поиска — UTC, цены — RUB. "
        "Оплата и возврат учитываются без внешнего банка. Месячный отчёт использует обновляемый снимок данных.",
    )
    install_handlers(application)
    for router in (
        catalog.router,
        flight_seats.router,
        bookings.router,
        reports.router,
    ):
        application.include_router(router)

    @application.get("/health", tags=["health"])
    def health(request: Request):
        with request.app.state.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok"}

    return application


app = create_app()
