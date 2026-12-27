"""Add a separate M11 audit chain without certifying or changing older events."""
from secrets import token_hex

import sqlalchemy as sa
from alembic import op

revision = "0009_audit_chain"
down_revision = "0008_aud_venue_trades"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "audit_seals",
        sa.Column("event_id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("digest", sa.String(64), nullable=False),
    )
    head = op.create_table(
        "audit_head",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("identity", sa.String(32), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
    )
    op.bulk_insert(head, [{
        "id": 1, "identity": token_hex(16), "count": 0, "digest": "0" * 64,
    }])


def downgrade() -> None:
    # Never strip integrity evidence from a populated journal.
    if op.get_bind().scalar(sa.text("SELECT 1 FROM audit_seals LIMIT 1")) is not None:
        raise RuntimeError("Preserve the audit database. Use a fresh database for older versions.")
    op.drop_table("audit_head")
    op.drop_table("audit_seals")
