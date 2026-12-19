"""Store bounded public aggregate trades and sampled top-of-book observations."""
import sqlalchemy as sa
from alembic import op

revision = "0003_market_microstructure"
down_revision = "0002_market_candles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_aggregate_trades",
        sa.Column("source", sa.String(32), primary_key=True),
        sa.Column("symbol", sa.String(20), primary_key=True),
        sa.Column("trade_id", sa.BigInteger(), primary_key=True),
        sa.Column("trade_ms", sa.BigInteger(), nullable=False),
        sa.Column("price", sa.String(43), nullable=False),
        sa.Column("quantity", sa.String(43), nullable=False),
        sa.Column("buyer_maker", sa.Boolean(), nullable=False),
        sa.Column("first_id", sa.BigInteger(), nullable=False),
        sa.Column("last_id", sa.BigInteger(), nullable=False),
        sa.Column("received_ms", sa.BigInteger(), nullable=False),
        sa.Column("event_ms", sa.BigInteger(), nullable=True),
        sa.Column("origin", sa.String(12), nullable=False),
    )
    op.create_table(
        "market_book_quotes",
        sa.Column("source", sa.String(32), primary_key=True),
        sa.Column("symbol", sa.String(20), primary_key=True),
        sa.Column("update_id", sa.BigInteger(), primary_key=True),
        *[sa.Column(name, sa.String(43), nullable=False) for name in (
            "bid", "bid_quantity", "ask", "ask_quantity"
        )],
        sa.Column("received_ms", sa.BigInteger(), nullable=False),
    )

    op.create_index(
        "ix_market_aggregate_source_time", "market_aggregate_trades", ["source", "trade_ms"]
    )
    op.create_index("ix_market_book_source_time", "market_book_quotes", ["source", "received_ms"])


def downgrade() -> None:
    op.drop_index("ix_market_book_source_time", table_name="market_book_quotes")
    op.drop_index("ix_market_aggregate_source_time", table_name="market_aggregate_trades")
    op.drop_table("market_book_quotes")
    op.drop_table("market_aggregate_trades")
