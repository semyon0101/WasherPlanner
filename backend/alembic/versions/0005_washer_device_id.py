"""Bind an ESP device to a washer."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("washers", sa.Column("device_id", sa.String(length=12), nullable=True))
    op.create_unique_constraint("uq_washers_device_id", "washers", ["device_id"])


def downgrade() -> None:
    op.drop_constraint("uq_washers_device_id", "washers", type_="unique")
    op.drop_column("washers", "device_id")
