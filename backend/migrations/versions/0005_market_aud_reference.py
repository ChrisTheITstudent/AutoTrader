"""Persist public USDT/AUD reference observations."""
import sqlalchemy as sa
from alembic import op

revision = "0005_market_aud_reference"
down_revision = "0004_market_depth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_aud_references",
        sa.Column("source", sa.String(32), primary_key=True),
        sa.Column("pair", sa.String(20), primary_key=True),
        sa.Column("trade_id", sa.BigInteger(), primary_key=True),
        sa.Column("trade_ms", sa.BigInteger(), nullable=False),
        sa.Column("received_ms", sa.BigInteger(), nullable=False),
        sa.Column("aud_per_usdt", sa.String(43), nullable=False),
    )
    op.create_index(
        "ix_market_aud_reference_time", "market_aud_references", ["source", "pair", "trade_ms"]
    )


def downgrade() -> None:
    op.drop_index("ix_market_aud_reference_time", table_name="market_aud_references")
    op.drop_table("market_aud_references")
