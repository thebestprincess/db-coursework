import psycopg


def refresh_daily_sales(conn):
    conn.execute("REFRESH MATERIALIZED VIEW public.mv_daily_sales")


if __name__ == "__main__":
    with psycopg.connect("") as conn:
        refresh_daily_sales(conn)
    print("Данные о продажах по дням обновлены")
