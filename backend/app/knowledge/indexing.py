"""Build source data and index rows in the caller's publication transaction."""

import re

from app.db.models import Chunk, Normalized, SourceBlock
from app.knowledge.split import split
from sqlalchemy import insert, text


def check_index(s):
    s.execute(text("SET SESSION innodb_ft_enable_stopword=OFF"))
    ddl = s.execute(text("SHOW CREATE TABLE document_chunks")).one()[1].lower()
    if (
        s.scalar(text("select @@ngram_token_size")) != 2
        or "with parser" not in ddl
        or "ngram" not in ddl
    ):
        raise RuntimeError("ngram unavailable")


def index_version(s, vid, parsed):
    check_index(s)
    blocks, chunks = split(parsed)
    if not blocks or not chunks:
        raise ValueError("no blocks")
    s.add(Normalized(version_id=vid, body=parsed.text))
    s.flush()
    for block in blocks:
        block["version_id"] = vid
    for chunk in chunks:
        chunk["version_id"] = vid
        chunk["terms"] = " ".join(dict.fromkeys(re.findall(r"[\w.+#-]+", chunk["body"])))
    for model, rows in ((SourceBlock, blocks), (Chunk, chunks)):
        for start in range(0, len(rows), 250):
            s.execute(insert(model), rows[start : start + 250])
    s.flush()
