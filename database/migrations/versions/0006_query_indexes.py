"""Indexes for a flight's bookings and passenger history"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("idx_bookings_flight_created", "bookings", ["flight_id", "created_at", "id"])
    op.create_index("idx_bookings_passenger", "bookings", ["passenger_id", "flight_id"])


def downgrade():
    op.drop_index("idx_bookings_passenger", table_name="bookings")
    op.drop_index("idx_bookings_flight_created", table_name="bookings")
