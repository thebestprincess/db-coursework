"""Enforce booking/ticket rules and audit both entities"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
CREATE TABLE public.audit_log (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    entity text NOT NULL,
    entity_id bigint NOT NULL,
    operation text NOT NULL,
    changed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    old_data jsonb,
    new_data jsonb,

    CONSTRAINT chk_audit_log_entity
        CHECK (entity IN ('bookings', 'tickets')),
    CONSTRAINT chk_audit_log_operation
        CHECK (operation IN ('INSERT', 'UPDATE', 'DELETE'))
);

CREATE FUNCTION public.check_booking_status() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'pending' THEN
            RAISE EXCEPTION 'New booking must be pending' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;

    IF NEW.status = OLD.status THEN
        RETURN NEW;
    END IF;

    IF NOT ((OLD.status = 'pending' AND NEW.status IN ('paid', 'cancelled'))
         OR (OLD.status = 'paid' AND NEW.status = 'cancelled')) THEN
        RAISE EXCEPTION 'Invalid booking status transition' USING ERRCODE = '23514';
    END IF;

    IF NEW.status = 'paid' AND NOT EXISTS (
        SELECT 1
        FROM public.payments p
        WHERE p.booking_id = NEW.id
    ) THEN
        RAISE EXCEPTION 'Payment required' USING ERRCODE = '23514';
    END IF;

    IF NEW.status = 'cancelled' AND (
        EXISTS (
            SELECT 1
            FROM public.booking_items bi
            WHERE bi.booking_id = NEW.id AND bi.active)
        OR EXISTS (
            SELECT 1
            FROM public.tickets t
            JOIN public.booking_items bi ON bi.id = t.booking_item_id
            WHERE bi.booking_id = NEW.id AND t.status = 'valid'
        )
        OR EXISTS (
            SELECT 1
            FROM public.payments p
            WHERE
                p.booking_id = NEW.id
                AND NOT EXISTS (
                    SELECT 1
                    FROM public.refunds r
                    WHERE r.payment_id = p.id AND r.amount = p.amount
                )
        )
    ) THEN
        RAISE EXCEPTION 'Release seats, void tickets and refund before cancellation' USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;
CREATE TRIGGER booking_status_guard BEFORE INSERT OR UPDATE OF status ON public.bookings
FOR EACH ROW EXECUTE FUNCTION public.check_booking_status();

CREATE FUNCTION public.check_ticket_issue() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
DECLARE
    v_status text;
    v_active boolean;
    v_booking_id bigint;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.booking_item_id <> OLD.booking_item_id
           OR (OLD.status = 'void' AND NEW.status <> 'void') THEN
            RAISE EXCEPTION 'Cannot reassign or reactivate ticket' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;

    -- Payment inserts tickets BEFORE changing booking.status to paid.
    SELECT
        b.id,
        b.status,
        bi.active
    INTO
        v_booking_id,
        v_status,
        v_active
    FROM public.booking_items bi
    JOIN public.bookings b ON b.id = bi.booking_id
    WHERE bi.id = NEW.booking_item_id
    FOR UPDATE OF b;

    IF NOT FOUND OR NOT v_active OR v_status = 'cancelled' OR NEW.status <> 'valid'
        OR NOT EXISTS (
            SELECT 1
            FROM public.payments p
            WHERE p.booking_id = v_booking_id
        ) THEN
            RAISE EXCEPTION 'Ticket requires payment and an active booking item' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER ticket_issue_guard BEFORE INSERT OR UPDATE ON public.tickets
FOR EACH ROW EXECUTE FUNCTION public.check_ticket_issue();

CREATE FUNCTION public.audit_entity_change() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND NEW IS NOT DISTINCT FROM OLD THEN
        RETURN NULL;
    END IF;
    INSERT INTO public.audit_log(entity, entity_id, operation, old_data, new_data)
    VALUES (
        TG_TABLE_NAME,
        CASE WHEN TG_OP = 'DELETE' THEN OLD.id ELSE NEW.id END,
        TG_OP,
        CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE to_jsonb(OLD) END,
        CASE WHEN TG_OP = 'DELETE' THEN NULL ELSE to_jsonb(NEW) END
    );
    RETURN NULL;
END;
$$;
CREATE TRIGGER bookings_audit AFTER INSERT OR UPDATE OR DELETE ON public.bookings
FOR EACH ROW EXECUTE FUNCTION public.audit_entity_change();
CREATE TRIGGER tickets_audit AFTER INSERT OR UPDATE OR DELETE ON public.tickets
FOR EACH ROW EXECUTE FUNCTION public.audit_entity_change();

REVOKE ALL ON TABLE public.audit_log
FROM PUBLIC;
REVOKE ALL ON FUNCTION
    public.check_booking_status(),
    public.check_ticket_issue(),
    public.audit_entity_change()
FROM PUBLIC;
""")


def downgrade():
    op.execute("""
DROP TRIGGER tickets_audit ON public.tickets;
DROP TRIGGER bookings_audit ON public.bookings;
DROP TRIGGER ticket_issue_guard ON public.tickets;
DROP TRIGGER booking_status_guard ON public.bookings;
DROP FUNCTION public.audit_entity_change();
DROP FUNCTION public.check_ticket_issue();
DROP FUNCTION public.check_booking_status();
DROP TABLE public.audit_log;
""")
