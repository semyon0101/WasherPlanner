"""Replace the washer running flag with an operating status."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    operating_status = sa.Enum(
        "idle", "washing", "spinning",
        name="washer_operating_status", native_enum=False, create_constraint=True,
    )
    op.add_column(
        "washers",
        sa.Column("operating_status", operating_status, server_default="idle", nullable=False),
    )
    washers = sa.table(
        "washers",
        sa.column("is_running", sa.Boolean),
        sa.column("operating_status", sa.String),
    )
    op.execute(
        washers.update()
        .where(washers.c.is_running.is_(True))
        .values(operating_status=op.inline_literal("washing"))
    )
    op.drop_column("washers", "is_running")


def downgrade() -> None:
    op.add_column(
        "washers",
        sa.Column("is_running", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    washers = sa.table(
        "washers",
        sa.column("is_running", sa.Boolean),
        sa.column("operating_status", sa.String),
    )
    op.execute(
        washers.update()
        .where(washers.c.operating_status != op.inline_literal("idle"))
        .values(is_running=sa.true())
    )
    op.drop_column("washers", "operating_status")
