"""Store sampled USDT/AUD quotes separately from trades."""
import sqlalchemy as sa
from alembic import op

revision = "0007_market_aud_quotes"
down_revision = "0006_market_venue_reference"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_aud_quotes",
        sa.Column("source", sa.String(32), primary_key=True),
        sa.Column("pair", sa.String(20), primary_key=True),
        sa.Column("event_ms", sa.BigInteger(), primary_key=True),
        sa.Column("received_ms", sa.BigInteger(), nullable=False),
        *(sa.Column(name, sa.String(43), nullable=False)
          for name in ("bid", "ask", "bid_qty", "ask_qty")),
    )


def downgrade() -> None:
    op.drop_table("market_aud_quotes")
