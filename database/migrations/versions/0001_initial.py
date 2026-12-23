"""initial schema"""
from alembic import op

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''
CREATE TABLE airports (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code varchar(3) NOT NULL UNIQUE,
    city varchar(100) NOT NULL
);

CREATE TABLE airlines (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name varchar(200) NOT NULL UNIQUE
);

CREATE TABLE aircraft (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    registration varchar(100) NOT NULL UNIQUE,
    airline_id bigint NOT NULL REFERENCES airlines(id)
);

CREATE TABLE seats (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    aircraft_id bigint NOT NULL REFERENCES aircraft(id),
    number varchar(10) NOT NULL,

    UNIQUE (aircraft_id, number)
);

CREATE TABLE flights (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    number varchar(20) NOT NULL,
    aircraft_id bigint NOT NULL REFERENCES aircraft(id),
    departure_id bigint NOT NULL REFERENCES airports(id),
    destination_id bigint NOT NULL REFERENCES airports(id),
    departure_at timestamptz NOT NULL,
    arrival_at timestamptz NOT NULL,

    CHECK (departure_id <> destination_id),
    CHECK (arrival_at > departure_at),
    UNIQUE (number, departure_at)
);

CREATE TABLE flight_seats (
    flight_id bigint NOT NULL REFERENCES flights(id),
    seat_id bigint NOT NULL REFERENCES seats(id),
    price numeric(12, 2) NOT NULL CHECK (price > 0),

    PRIMARY KEY (flight_id, seat_id)
);

CREATE FUNCTION public.check_flight_seat_aircraft() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_flight_aircraft bigint;
    v_seat_aircraft bigint;
BEGIN
    UPDATE public.flights
    SET aircraft_id = aircraft_id
    WHERE id = NEW.flight_id
    RETURNING aircraft_id INTO v_flight_aircraft;

    UPDATE public.seats
    SET aircraft_id = aircraft_id
    WHERE id = NEW.seat_id
    RETURNING aircraft_id INTO v_seat_aircraft;

    IF v_flight_aircraft <> v_seat_aircraft THEN
        RAISE EXCEPTION 'Seat must belong to the flight aircraft' USING ERRCODE = '23503';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER flight_seat_aircraft_guard
BEFORE INSERT OR UPDATE OF flight_id, seat_id ON public.flight_seats
FOR EACH ROW EXECUTE FUNCTION public.check_flight_seat_aircraft();

CREATE FUNCTION public.prevent_assigned_aircraft_change() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
    IF TG_TABLE_NAME = 'flights' THEN
        IF EXISTS (SELECT 1 FROM public.flight_seats WHERE flight_id = OLD.id) THEN
            RAISE EXCEPTION 'Cannot change aircraft of a flight with assigned seats' USING ERRCODE = '23503';
        END IF;
    ELSIF EXISTS (SELECT 1 FROM public.flight_seats WHERE seat_id = OLD.id) THEN
        RAISE EXCEPTION 'Cannot change aircraft of a seat assigned to flights' USING ERRCODE = '23503';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER assigned_flight_aircraft_guard BEFORE UPDATE OF aircraft_id ON public.flights
FOR EACH ROW WHEN (OLD.aircraft_id IS DISTINCT FROM NEW.aircraft_id)
EXECUTE FUNCTION public.prevent_assigned_aircraft_change();

CREATE TRIGGER assigned_seat_aircraft_guard BEFORE UPDATE OF aircraft_id ON public.seats
FOR EACH ROW WHEN (OLD.aircraft_id IS DISTINCT FROM NEW.aircraft_id)
EXECUTE FUNCTION public.prevent_assigned_aircraft_change();

CREATE TABLE customers (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email varchar(100) NOT NULL UNIQUE
);

CREATE TABLE passengers (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    full_name varchar(100) NOT NULL,
    document_number varchar(50) NOT NULL UNIQUE CHECK (document_number <> '')
);

CREATE TYPE booking_status AS ENUM ('pending', 'paid', 'cancelled');

CREATE TABLE bookings (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id bigint NOT NULL REFERENCES customers(id),
    flight_id bigint NOT NULL,
    seat_id bigint NOT NULL,
    passenger_id bigint NOT NULL REFERENCES passengers(id),
    price numeric(12, 2) NOT NULL CHECK (price > 0),
    status booking_status NOT NULL DEFAULT 'pending',
    created_at timestamptz NOT NULL DEFAULT now(),

    FOREIGN KEY (flight_id, seat_id) REFERENCES flight_seats(flight_id, seat_id)
);

CREATE UNIQUE INDEX one_active_seat ON bookings(flight_id, seat_id)
WHERE status IN ('pending', 'paid');

CREATE UNIQUE INDEX one_active_passenger ON bookings(flight_id, passenger_id)
WHERE status IN ('pending', 'paid');

CREATE FUNCTION public.create_booking(p_customer bigint, p_flight bigint, p_passenger bigint, p_seat bigint)
RETURNS TABLE (booking_id bigint, status booking_status, total_amount numeric)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE v_price numeric; v_id bigint;
BEGIN
    SELECT fs.price INTO v_price
    FROM public.flight_seats fs
    JOIN public.flights f ON f.id = fs.flight_id
    WHERE fs.flight_id = p_flight AND fs.seat_id = p_seat AND f.departure_at > now()

    FOR UPDATE OF fs;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Flight or seat unavailable' USING ERRCODE = 'P0002';
    END IF;
    IF EXISTS (
        SELECT 1 FROM public.bookings b
        WHERE b.flight_id = p_flight AND b.seat_id = p_seat
            AND b.status IN ('pending', 'paid')
    ) THEN
        RAISE EXCEPTION 'Seat already booked' USING ERRCODE = '23505';
    END IF;

    INSERT INTO public.bookings(customer_id, flight_id, seat_id, passenger_id, price)
    VALUES (p_customer, p_flight, p_seat, p_passenger, v_price)
    RETURNING id INTO v_id;

    RETURN QUERY SELECT v_id, 'pending'::booking_status, v_price;
END;
$$;
REVOKE ALL ON FUNCTION public.create_booking(bigint, bigint, bigint, bigint) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.check_flight_seat_aircraft(), public.prevent_assigned_aircraft_change() FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
''')


def downgrade():
    op.execute('DROP FUNCTION public.create_booking(bigint, bigint, bigint, bigint)')
    for table in ('bookings', 'passengers', 'customers', 'flight_seats', 'flights', 'seats', 'aircraft', 'airlines', 'airports'):
        op.drop_table(table)
    op.execute('DROP FUNCTION public.check_flight_seat_aircraft(), public.prevent_assigned_aircraft_change()')
    op.execute('DROP TYPE public.booking_status')
