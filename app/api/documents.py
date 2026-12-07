"""GET /documents/{id} and GET /chunks/{id}: where a citation link goes (BRIEF section 7).

The same rule as retrieval, applied again at the link: the document must be active and one of
the caller's groups must be in its ACL. The caller's groups come from the database on this
request (current_user), never from the token. A document or chunk that fails the rule gets the
same 404 and the same body as one that does not exist, so the endpoint cannot be used to find
out which documents exist.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import BaseModel
from sqlalchemy import Engine

from app.auth.deps import current_user
from app.db.documents import get_chunk, get_document
from app.db.session import get_engine
from app.db.users import User

router = APIRouter()

NOT_FOUND = "No such document."
# Ids are bigint. A larger number would make the database raise an error (a 500), so it is
# refused here as a bad request instead.
BigId = Annotated[int, Path(ge=1, le=2**63 - 1)]


class SectionOut(BaseModel):
    chunk_id: int
    ordinal: int
    heading_path: str
    text: str


class DocumentOut(BaseModel):
    id: int
    title: str
    classification: str
    synthetic: bool
    sections: list[SectionOut]


class ChunkOut(BaseModel):
    id: int
    document_id: int
    title: str
    classification: str
    ordinal: int
    heading_path: str
    text: str


@router.get("/documents/{document_id}")
def read_document(
    document_id: BigId,
    user: Annotated[User, Depends(current_user)],
    engine: Annotated[Engine, Depends(get_engine)],
) -> DocumentOut:
    document = get_document(engine, document_id, user.group_ids)
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    return DocumentOut(
        id=document.id,
        title=document.title,
        classification=document.classification,
        synthetic=document.synthetic,
        sections=[SectionOut(**vars(s)) for s in document.sections],
    )


@router.get("/chunks/{chunk_id}")
def read_chunk(
    chunk_id: BigId,
    user: Annotated[User, Depends(current_user)],
    engine: Annotated[Engine, Depends(get_engine)],
) -> ChunkOut:
    chunk = get_chunk(engine, chunk_id, user.group_ids)
    if chunk is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    return ChunkOut(**vars(chunk))