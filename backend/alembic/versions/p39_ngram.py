"""Pin tokenizer before building the inverted index."""

import sqlalchemy as sa
from alembic import op

revision = "p39"
down_revision = "p38"


def upgrade():
    if op.get_bind().scalar(sa.text("SELECT @@ngram_token_size")) != 2:
        raise RuntimeError("ngram_token_size must be 2")
    op.execute("SET SESSION innodb_ft_enable_stopword=OFF")
    op.add_column("document_chunks", sa.Column("terms", sa.Text(), nullable=False))
    op.execute(
        "CREATE FULLTEXT INDEX ft_chunks ON document_chunks(title,body,terms) WITH PARSER ngram"
    )


def downgrade():
    op.drop_index("ft_chunks", table_name="document_chunks")
    op.drop_column("document_chunks", "terms")
