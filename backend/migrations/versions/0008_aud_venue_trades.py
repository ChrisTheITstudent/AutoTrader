"""Sample public USDT/AUD trades with original provider identifiers."""
import sqlalchemy as sa
from alembic import op

revision = "0008_aud_venue_trades"
down_revision = "0007_market_aud_quotes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "aud_venue_trades",
        sa.Column("source", sa.String(32), primary_key=True),
        sa.Column("pair", sa.String(20), primary_key=True),
        sa.Column("native_id", sa.String(36), primary_key=True),
        sa.Column("trade_ms", sa.BigInteger(), nullable=False),
        sa.Column("received_ms", sa.BigInteger(), nullable=False),
        sa.Column("aud_per_usdt", sa.String(43), nullable=False),
        sa.Column("quantity", sa.String(43), nullable=False),
    )
    op.create_index("ix_aud_venue_time", "aud_venue_trades", ["source", "pair", "trade_ms"])


def downgrade() -> None:
    op.drop_table("aud_venue_trades")
