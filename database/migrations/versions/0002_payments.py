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
    booking_item_id bigint NOT NULL,
    issued_at timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT uq_tickets_booking_item_id
        UNIQUE (booking_item_id),
    CONSTRAINT fk_tickets_booking_item_id
        FOREIGN KEY (booking_item_id)
        REFERENCES public.booking_items(id)
);

CREATE FUNCTION public.pay_booking(p_booking_id bigint, p_reference text)
RETURNS TABLE(payment_id bigint, ticket_ids bigint[])
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_booking public.bookings%ROWTYPE;
    v_payment public.payments%ROWTYPE;
    v_departure timestamptz;
    v_amount numeric;
BEGIN
    IF p_reference IS NULL OR length(btrim(p_reference)) = 0 OR length(p_reference) > 100 THEN
        RAISE EXCEPTION 'Invalid payment reference' USING ERRCODE = '23514';
    END IF;

    SELECT b.* INTO v_booking
    FROM public.bookings b
    WHERE b.id = p_booking_id FOR UPDATE;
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
        RETURN QUERY
            SELECT
                v_payment.id,
                array_agg(t.id ORDER BY t.id)
            FROM public.tickets t
            JOIN public.booking_items bi ON bi.id = t.booking_item_id
            WHERE bi.booking_id = p_booking_id;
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

    -- Lock matching booking items
    PERFORM bi.id
    FROM public.booking_items bi
    WHERE bi.booking_id = p_booking_id
    ORDER BY bi.id FOR UPDATE;

    SELECT sum(bi.price) INTO v_amount
    FROM public.booking_items bi
    WHERE bi.booking_id = p_booking_id;
    IF v_amount IS NULL OR EXISTS (
        SELECT 1
        FROM public.booking_items bi
        WHERE bi.booking_id = p_booking_id AND NOT bi.active
    ) THEN
        RAISE EXCEPTION 'Booking has no payable items' USING ERRCODE = 'P0001';
    END IF;

    INSERT INTO public.payments(booking_id, payment_reference, amount)
    VALUES (p_booking_id, p_reference, v_amount)
    RETURNING * INTO v_payment;

    INSERT INTO public.tickets(booking_item_id)
    SELECT bi.id
    FROM public.booking_items bi
    WHERE bi.booking_id = p_booking_id
    ORDER BY bi.id;

    UPDATE public.bookings
    SET status = 'paid'
    WHERE id = p_booking_id;

    RETURN QUERY
        SELECT
            v_payment.id,
            array_agg(t.id ORDER BY t.id)
        FROM public.tickets t
        JOIN public.booking_items bi ON bi.id = t.booking_item_id
        WHERE bi.booking_id = p_booking_id;
END;
$$;

REVOKE ALL ON FUNCTION public.pay_booking(bigint, text) FROM PUBLIC;
""")


def downgrade():
    op.execute("DROP FUNCTION public.pay_booking(bigint, text)")
    op.drop_table("tickets")
    op.drop_table("payments")
