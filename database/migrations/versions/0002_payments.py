"""Add atomic booking payment and ticket issuance"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
CREATE TABLE public.payments (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    booking_id bigint NOT NULL,
    payment_reference varchar(100) NOT NULL,
    amount numeric(12,2) NOT NULL,
    paid_at timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT uq_payments_booking_id
        UNIQUE (booking_id),
    CONSTRAINT fk_payments_bookings_id
        FOREIGN KEY (booking_id)
        REFERENCES public.bookings(id),
    CONSTRAINT uq_payments_payment_reference
        UNIQUE (payment_reference),
    CONSTRAINT chk_payments_payment_reference_length
        CHECK (length(btrim(payment_reference)) > 0),
    CONSTRAINT chk_payments_amount
        CHECK (amount > 0)
);

CREATE TABLE public.tickets (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    booking_id bigint NOT NULL,
    issued_at timestamptz NOT NULL DEFAULT now(),
    status text NOT NULL DEFAULT 'valid' CHECK (status IN ('valid', 'void')),

    CONSTRAINT uq_tickets_booking_id
        UNIQUE (booking_id),
    CONSTRAINT fk_tickets_booking_id
        FOREIGN KEY (booking_id)
        REFERENCES public.bookings(id)
);

CREATE FUNCTION public.pay_booking(p_booking_id bigint, p_reference text)
RETURNS TABLE(payment_id bigint, ticket_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_booking public.bookings%ROWTYPE;
    v_payment public.payments%ROWTYPE;
    v_departure timestamptz;
    v_ticket_id bigint;
BEGIN
    IF p_reference IS NULL OR length(btrim(p_reference)) = 0 OR length(p_reference) > 100 THEN
        RAISE EXCEPTION 'Invalid payment reference' USING ERRCODE = '23514';
    END IF;

    SELECT b.* INTO v_booking
    FROM public.bookings b
    WHERE b.id = p_booking_id
    FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Booking not found' USING ERRCODE = 'P0002';
    END IF;

    SELECT p.* INTO v_payment
    FROM public.payments p
    WHERE p.booking_id = p_booking_id;
    IF FOUND THEN
        IF v_booking.status <> 'paid' OR v_payment.payment_reference <> p_reference THEN
            RAISE EXCEPTION 'Booking already paid or unavailable' USING ERRCODE = 'P0001';
        END IF;

        -- Retry returns the original result
        SELECT t.id INTO v_ticket_id
        FROM public.tickets t
        WHERE t.booking_id = p_booking_id;
        RETURN QUERY SELECT v_payment.id, v_ticket_id;
        RETURN;
    END IF;

    IF v_booking.status <> 'pending' THEN
        RAISE EXCEPTION 'Booking must be pending' USING ERRCODE = 'P0001';
    END IF;

    SELECT f.departure_at INTO v_departure
    FROM public.flights f
    WHERE f.id = v_booking.flight_id FOR SHARE;
    IF v_departure <= clock_timestamp() THEN
        RAISE EXCEPTION 'Flight has departed' USING ERRCODE = 'P0002';
    END IF;

    INSERT INTO public.payments(booking_id, payment_reference, amount)
    VALUES (p_booking_id, p_reference, v_booking.price)
    RETURNING * INTO v_payment;

    INSERT INTO public.tickets(booking_id)
    VALUES (p_booking_id)
    RETURNING id INTO v_ticket_id;

    UPDATE public.bookings
    SET status = 'paid'
    WHERE id = p_booking_id;

    RETURN QUERY SELECT v_payment.id, v_ticket_id;
END;
$$;

REVOKE ALL ON FUNCTION public.pay_booking(bigint, text) FROM PUBLIC;
""")


def downgrade():
    op.execute("DROP FUNCTION public.pay_booking(bigint, text)")
    op.drop_table("tickets")
    op.drop_table("payments")
