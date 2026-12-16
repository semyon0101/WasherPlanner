"""Extend the set of washer operating statuses."""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

CONSTRAINT_NAME = "washer_operating_status"
PREVIOUS_STATUSES = ("idle", "washing", "spinning")
OPERATING_STATUSES = (
    "idle", "starting", "washing", "rinsing", "spinning", "completed", "working_unknown",
)


def upgrade() -> None:
    op.drop_constraint(CONSTRAINT_NAME, "washers", type_="check")
    op.alter_column(
        "washers", "operating_status", existing_type=sa.String(8), type_=sa.String(15),
    )
    op.create_check_constraint(
        CONSTRAINT_NAME, "washers", sa.column("operating_status").in_(OPERATING_STATUSES)
    )


def downgrade() -> None:
    op.drop_constraint(CONSTRAINT_NAME, "washers", type_="check")
    washers = sa.table("washers", sa.column("operating_status", sa.String))
    operating_status = washers.c.operating_status
    op.execute(
        washers.update()
        .where(operating_status.not_in(PREVIOUS_STATUSES))
        .values(operating_status=sa.case((operating_status == "completed", "idle"), else_="washing"))
    )
    op.alter_column(
        "washers", "operating_status", existing_type=sa.String(15), type_=sa.String(8),
    )
    op.create_check_constraint(
        CONSTRAINT_NAME, "washers", sa.column("operating_status").in_(PREVIOUS_STATUSES)
    )
