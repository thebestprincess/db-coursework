"""Indexes for booking detail and full passenger history, including cancellations."""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("idx_booking_items_booking", "booking_items", ["booking_id"])
    op.create_index(
        "idx_booking_items_passenger", "booking_items", ["passenger_id", "booking_id"]
    )


def downgrade():
    op.drop_index("idx_booking_items_passenger", table_name="booking_items")
    op.drop_index("idx_booking_items_booking", table_name="booking_items")
