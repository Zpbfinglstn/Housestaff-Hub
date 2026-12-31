from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from crud import presentations as crud_presentations
from database import get_db
from models import Article
from schemas import PresentationBrief, SearchResultItem, SearchResponse
from services import phi_guard
from services.embedding_service import cosine_similarity, get_embedder

router = APIRouter()


@router.get("", response_model=SearchResponse)
def search(
    q: str = Query(..., min_length=1, max_length=200),
    limit: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
):
    # FastAPI skips annotated validators on required Query params, so this
    # one is checked explicitly (identifiers tier).
    phi_guard.require_clean(q, phi_guard.IDENTIFIERS)
    if not q.strip():
        raise HTTPException(status_code=400, detail="Query cannot be empty")

    # Semantic search over stored document vectors; ranked keyword search
    # is the fallback when semantic search is off or no vectors exist yet.
    output: list = _semantic_search(db, q, limit)
    if not output:
        output = _keyword_search(db, q, limit)

    return SearchResponse(
        query=q,
        results=output,
        total_results=len(output),
    )


def _presentations(article: Article) -> list[PresentationBrief]:
    return [PresentationBrief(fellow_name=row["fellow_name"], date=row["date"])
            for row in crud_presentations.history(article)]


def _semantic_search(db: Session, q: str, limit: int) -> list:
    """Rank articles by cosine similarity between the query vector and the
    stored document-chunk vectors (best chunk per article). Returns [] when
    semantic search is unavailable or nothing matches."""
    embedder = get_embedder()
    if embedder is None:
        return []

    query_vector = embedder.encode_text(q)

    rows = db.execute(
        text("""
            SELECT d.article_id, d.embedding, a.title, a.abstract, a.doi
            FROM documents d
            JOIN articles a ON a.id = d.article_id
            WHERE d.embedding IS NOT NULL
        """)
    ).fetchall()

    import json

    best: dict[str, tuple[float, str, str, str | None]] = {}
    for article_id, embedding_json, title, abstract, doi in rows:
        try:
            vector = json.loads(embedding_json)
        except (TypeError, ValueError):
            continue
        similarity = cosine_similarity(query_vector, vector)
        current = best.get(article_id)
        if current is None or similarity > current[0]:
            best[article_id] = (similarity, title, abstract, doi)

    ranked = sorted(best.items(), key=lambda kv: kv[1][0], reverse=True)[:limit]

    output = []
    for article_id, (similarity, title, abstract, doi) in ranked:
        presentations = _presentations(db.get(Article, article_id))
        output.append(
            SearchResultItem(
                article_id=str(article_id),
                title=title,
                abstract=abstract,
                similarity=round(float(similarity), 2),
                doi=doi,
                presentations=presentations,
            )
        )
    return output


def _keyword_search(db: Session, q: str, limit: int) -> list:
    """Ranked keyword fallback: title matches first, then abstract matches."""
    title_hits = (
        db.query(Article)
        .filter(Article.title.ilike(f"%{q}%"))
        .order_by(Article.updated_at.desc())
        .all()
    )
    articles = list(title_hits[:limit])
    if len(articles) < limit:
        title_ids = [a.id for a in title_hits]
        abstract_hits = (
            db.query(Article)
            .filter(Article.abstract.ilike(f"%{q}%"))
            .filter(Article.id.notin_(title_ids) if title_ids else Article.id.isnot(None))
            .order_by(Article.updated_at.desc())
            .limit(limit - len(articles))
            .all()
        )
        articles.extend(abstract_hits)

    output = []
    for article in articles:
        presentations = _presentations(article)
        output.append(
            SearchResultItem(
                article_id=str(article.id),
                title=article.title,
                abstract=article.abstract,
                similarity=0.5,
                doi=article.doi,
                presentations=presentations,
            )
        )
    return output