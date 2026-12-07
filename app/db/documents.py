"""Reading one document or one chunk for a person who followed a citation link.

The rule is the retrieval rule, written in SQL again so that no row is fetched and then checked
afterwards: a document is readable only if it is `active` and the ACL has a row for at least one
of the caller's groups. A document that fails the rule returns nothing, the same as one that does
not exist. Each function is a single statement, so the check and the read see the same snapshot.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import Engine, text

# One statement, one row per section. No rows means: no such document, retired, or not yours.
# (A document with no chunks also returns nothing. Ingestion never stores one.)
_DOCUMENT = text(
    """
    SELECT d.id AS document_id, d.title, d.classification, d.synthetic,
           c.id AS chunk_id, c.ordinal, c.heading_path, c.text
    FROM documents d
    JOIN chunks c ON c.document_id = d.id
    WHERE d.id = :id
      AND d.status = 'active'
      AND EXISTS (
          SELECT 1 FROM document_acl a
          WHERE a.document_id = d.id
            AND a.group_id = ANY(CAST(:group_ids AS bigint[]))
      )
    ORDER BY c.ordinal
    """
)
_CHUNK = text(
    """
    SELECT c.id AS chunk_id, c.document_id, d.title, d.classification,
           c.ordinal, c.heading_path, c.text
    FROM chunks c
    JOIN documents d ON d.id = c.document_id
    WHERE c.id = :id
      AND d.status = 'active'
      AND EXISTS (
          SELECT 1 FROM document_acl a
          WHERE a.document_id = d.id
            AND a.group_id = ANY(CAST(:group_ids AS bigint[]))
      )
    """
)


@dataclass(frozen=True)
class Section:
    chunk_id: int
    ordinal: int
    heading_path: str
    text: str


@dataclass(frozen=True)
class DocumentView:
    id: int
    title: str
    classification: str
    synthetic: bool
    sections: tuple[Section, ...]


@dataclass(frozen=True)
class ChunkView:
    id: int
    document_id: int
    title: str
    classification: str
    ordinal: int
    heading_path: str
    text: str


def get_document(engine: Engine, document_id: int, group_ids: Sequence[int]) -> DocumentView | None:
    with engine.connect() as conn:
        rows = conn.execute(_DOCUMENT, {"id": document_id, "group_ids": list(group_ids)}).all()
    if not rows:
        return None
    first = rows[0]
    return DocumentView(
        id=first.document_id,
        title=first.title,
        classification=first.classification,
        synthetic=first.synthetic,
        sections=tuple(
            Section(r.chunk_id, r.ordinal, r.heading_path, r.text) for r in rows
        ),
    )


def get_chunk(engine: Engine, chunk_id: int, group_ids: Sequence[int]) -> ChunkView | None:
    with engine.connect() as conn:
        row = conn.execute(_CHUNK, {"id": chunk_id, "group_ids": list(group_ids)}).first()
    if row is None:
        return None
    return ChunkView(
        id=row.chunk_id,
        document_id=row.document_id,
        title=row.title,
        classification=row.classification,
        ordinal=row.ordinal,
        heading_path=row.heading_path,
        text=row.text,
    )