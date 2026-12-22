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
    name text NOT NULL UNIQUE
);

CREATE TABLE aircraft (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    registration varchar(100) NOT NULL UNIQUE,
    airline_id bigint NOT NULL REFERENCES airlines(id)
);

CREATE TABLE seats (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    aircraft_id bigint NOT NULL REFERENCES aircraft(id),
    number text NOT NULL,

    UNIQUE (aircraft_id, number), 
    UNIQUE (id, aircraft_id)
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
    UNIQUE (number, departure_at), 
    UNIQUE (id, aircraft_id)
);

CREATE TABLE flight_seats (
    flight_id bigint NOT NULL,
    seat_id bigint NOT NULL,
    aircraft_id bigint NOT NULL,
    price numeric(12, 2) NOT NULL CHECK (price > 0),

    PRIMARY KEY (flight_id, seat_id),

    FOREIGN KEY (flight_id, aircraft_id) REFERENCES flights(id, aircraft_id),
    FOREIGN KEY (seat_id, aircraft_id) REFERENCES seats(id, aircraft_id)
);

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
    flight_id bigint NOT NULL REFERENCES flights(id),
    status booking_status NOT NULL DEFAULT 'pending',
    created_at timestamptz NOT NULL DEFAULT now(),

    UNIQUE (id, flight_id)
);

CREATE TABLE booking_items (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    booking_id bigint NOT NULL,
    flight_id bigint NOT NULL,
    seat_id bigint NOT NULL,
    passenger_id bigint NOT NULL REFERENCES passengers(id),
    price numeric(12, 2) NOT NULL CHECK (price > 0),
    active boolean NOT NULL DEFAULT true,

    FOREIGN KEY (booking_id, flight_id) REFERENCES bookings(id, flight_id),
    FOREIGN KEY (flight_id, seat_id) REFERENCES flight_seats(flight_id, seat_id)
);

CREATE UNIQUE INDEX one_active_seat ON booking_items(flight_id, seat_id) WHERE active;
CREATE UNIQUE INDEX one_active_passenger ON booking_items(flight_id, passenger_id) WHERE active;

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
        SELECT 1 FROM public.booking_items bi
        WHERE bi.flight_id = p_flight AND bi.seat_id = p_seat AND bi.active
    ) THEN
        RAISE EXCEPTION 'Seat already booked' USING ERRCODE = '23505';
    END IF;

    INSERT INTO public.bookings(customer_id, flight_id) 
    VALUES (p_customer, p_flight) 
    RETURNING id INTO v_id;

    INSERT INTO public.booking_items(booking_id, flight_id, seat_id, passenger_id, price)
    VALUES (v_id, p_flight, p_seat, p_passenger, v_price);
    RETURN QUERY SELECT v_id, 'pending'::booking_status, v_price;
END;
$$;
REVOKE ALL ON FUNCTION public.create_booking(bigint, bigint, bigint, bigint) FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
''')


def downgrade():
    op.execute('DROP FUNCTION public.create_booking(bigint, bigint, bigint, bigint)')
    for table in ('booking_items', 'bookings', 'passengers', 'customers', 'flight_seats', 'flights', 'seats', 'aircraft', 'airlines', 'airports'):
        op.drop_table(table)
    op.execute('DROP TYPE public.booking_status')
