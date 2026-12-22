"""Add atomic cancellation, ticket invalidation and full refunds"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
ALTER TABLE public.tickets
ADD COLUMN status text NOT NULL DEFAULT 'valid'
CHECK (status IN ('valid', 'void'));

CREATE TABLE public.refunds (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    payment_id bigint NOT NULL,
    amount numeric(12,2) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT uq_refunds_payment_id
        UNIQUE (payment_id),
    CONSTRAINT fk_refunds_payment_id
        FOREIGN KEY (payment_id)
        REFERENCES public.payments(id),
    CONSTRAINT uq_chk_refunds_amount
        CHECK (amount > 0)
);

CREATE FUNCTION public.cancel_booking(p_booking_id bigint)
RETURNS TABLE(status text, refund_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_booking public.bookings%ROWTYPE;
    v_payment public.payments%ROWTYPE;
    v_refund_id bigint;
    v_departure timestamptz;
BEGIN
    SELECT b.* INTO v_booking
    FROM public.bookings b
    WHERE b.id = p_booking_id
    FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Booking not found' USING ERRCODE = 'P0002';
    END IF;

    IF v_booking.status = 'cancelled' THEN
        SELECT r.id INTO v_refund_id
        FROM public.refunds r
        JOIN public.payments p ON p.id = r.payment_id
        WHERE p.booking_id = p_booking_id;

        RETURN QUERY
            SELECT 'cancelled'::text, v_refund_id;
        RETURN;
    END IF;

    SELECT f.departure_at INTO v_departure
    FROM public.flights f
    WHERE f.id = v_booking.flight_id
    FOR SHARE;
    IF v_departure <= clock_timestamp() THEN
        RAISE EXCEPTION 'Flight has departed' USING ERRCODE = 'P0002';
    END IF;

    PERFORM bi.id
    FROM public.booking_items bi
    WHERE bi.booking_id = p_booking_id
    ORDER BY bi.id
    FOR UPDATE;

    SELECT p.* INTO v_payment
    FROM public.payments p
    WHERE p.booking_id = p_booking_id;
    IF (v_booking.status = 'paid' AND v_payment.id IS NULL)
        OR (v_booking.status = 'pending' AND v_payment.id IS NOT NULL) THEN
        RAISE EXCEPTION 'Inconsistent payment state' USING ERRCODE = 'P0001';
    END IF;
    IF v_payment.id IS NOT NULL THEN
        -- Full refund of the original payment, not today's seat price.
        INSERT INTO public.refunds(payment_id, amount) VALUES (v_payment.id, v_payment.amount)
            RETURNING id INTO v_refund_id;
    END IF;

    UPDATE public.tickets t
    SET status = 'void'
    FROM public.booking_items bi
    WHERE bi.id = t.booking_item_id AND bi.booking_id = p_booking_id;

    UPDATE public.booking_items
    SET active = false
    WHERE booking_id = p_booking_id;

    UPDATE public.bookings
    SET status = 'cancelled'
    WHERE id = p_booking_id;

    RETURN QUERY SELECT 'cancelled'::text, v_refund_id;
END;
$$;

REVOKE ALL ON FUNCTION public.cancel_booking(bigint) FROM PUBLIC;
""")


def downgrade():
    op.execute("DROP FUNCTION public.cancel_booking(bigint)")
    op.drop_table("refunds")
    op.drop_column("tickets", "status")
