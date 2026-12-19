"""Store exact decimal strings for closed public market candles."""
import sqlalchemy as sa
from alembic import op

revision = "0002_market_candles"
down_revision = "0001_audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_candles",
        sa.Column("source", sa.String(32), primary_key=True),
        sa.Column("symbol", sa.String(20), primary_key=True),
        sa.Column("interval", sa.String(8), primary_key=True),
        sa.Column("open_ms", sa.BigInteger(), primary_key=True),
        sa.Column("close_ms", sa.BigInteger(), nullable=False),
        *[sa.Column(name, sa.String(43), nullable=False) for name in (
            "open", "high", "low", "close", "volume", "quote_volume"
        )],
        sa.Column("trades", sa.BigInteger(), nullable=False),
        sa.Column("ingested_ms", sa.BigInteger(), nullable=False),
        sa.Column("ingest_method", sa.String(12), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("market_candles")
