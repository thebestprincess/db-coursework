"""Run after seeding: python scripts/demo.py [--base-url URL] [--full]."""

import argparse
from uuid import uuid4
import httpx


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument(
        "--full",
        action="store_true",
        help="Run booking, payment and cancellation",
    )
    args = parser.parse_args()
    with httpx.Client(base_url=args.base_url, timeout=20) as client:

        def request(method, url, **kwargs):
            result = client.request(method, url, **kwargs)
            if result.is_error:
                raise SystemExit(f"{method} {url}: {result.status_code} {result.text}")
            return result.json()

        flights = request("GET", "/flights", params={"q": "DEMO"})["items"]
        if not flights:
            raise SystemExit("Сначала выполните docker compose run --rm seed")
        flight_id = flights[0]["id"]
        seats = request(
            "GET", f"/flights/{flight_id}/seats", params={"available": True}
        )["items"]
        if not seats:
            raise SystemExit(
                "На демо-рейсе нет свободных мест. Добавьте места или новый рейс через Swagger."
            )
        tag = uuid4().hex
        customer = request("POST", "/customers", json={"email": tag + "@example.test"})
        passenger = request(
            "POST",
            "/passengers",
            json={"full_name": "Демо пассажир", "document_number": tag},
        )
        booking = request(
            "POST",
            "/bookings",
            json={
                "customer_id": customer["id"],
                "passenger_id": passenger["id"],
                "flight_id": flight_id,
                "seat_id": seats[0]["seat_id"],
            },
        )
        bid = booking["booking_id"]
        print("Бронирование:", booking)
        print("Подробности:", request("GET", f"/bookings/{bid}"))
        if args.full:
            print(
                "Оплата:",
                request(
                    "POST", f"/bookings/{bid}/payment", json={"payment_reference": tag}
                ),
            )
            print("Отмена:", request("POST", f"/bookings/{bid}/cancel"))
        else:
            print(
                "Бронирование сохранено. Для полного сценария оплаты и отмены используйте --full."
            )


if __name__ == "__main__":
    main()
