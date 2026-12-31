import uuid
from datetime import datetime

from sqlalchemy import or_
from sqlalchemy.orm import Session

from models import Article, ArticleLabel


# An explicit null empties these; for the other fields it means "leave alone".
CLEARABLE_FIELDS = frozenset({"doi", "pdf_url"})


def list_articles(
    db: Session,
    status: str | None = None,
    pool: str | None = None,
    search: str | None = None,
    limit: int = 50,
    offset: int = 0,
    label_ids: list[str] | None = None,
):
    query = db.query(Article)

    if status:
        query = query.filter(Article.status == status)

    if pool == "recommended":
        query = query.filter(Article.is_recommended == True)
    elif pool == "required":
        query = query.filter(Article.is_required == True)
    elif pool == "both":
        query = query.filter(or_(Article.is_recommended, Article.is_required))

    if search:
        query = query.filter(Article.title.ilike(f"%{search}%"))

    if label_ids:
        # Not a join: an article with two of the labels would be counted twice.
        query = query.filter(Article.labels.any(ArticleLabel.label_id.in_(label_ids)))

    total = query.count()
    articles = (
        query.order_by(Article.updated_at.desc())
        .limit(min(limit, 200))
        .offset(offset)
        .all()
    )
    return total, articles


def get_article(db: Session, article_id: str):
    return db.query(Article).filter(Article.id == article_id).first()


def create_article(db: Session, title: str, abstract: str, **kwargs):
    # Use provided id if present, otherwise generate one
    article_id = kwargs.pop("id", None) or str(uuid.uuid4())
    article = Article(id=article_id, title=title, abstract=abstract, **kwargs)
    db.add(article)
    db.commit()
    db.refresh(article)
    from services.audit import record_change

    record_change(db, "article", "create", after=article)
    return article


def update_article(db: Session, article: Article, update_data: dict):
    before = _snapshot(article)
    for key, value in update_data.items():
        if value is not None or key in CLEARABLE_FIELDS:
            setattr(article, key, value)
    db.commit()
    db.refresh(article)
    from services.audit import record_change

    record_change(db, "article", "update", entity_id=article.id, before=before, after=article)
    return article


def _snapshot(article: Article) -> dict:
    """Column values of ``article`` before any mutation (for audit ``before``)."""
    from services.audit import _serialize

    return _serialize(article)


def delete_article(db: Session, article: Article):
    """Delete the article, its documents and its uploaded PDF.

    The documents (with their embedding vectors) cascade with the row. The
    PDF file is removed when no other article points at the same stored
    name. The audit entry keeps the id and title only — the abstract must
    not linger in the log — and earlier entries for this id have their
    abstract redacted.
    """
    from models import ConferenceArticle
    from services.audit import record_change, redact_field
    from services.uploads import remove_stored_pdf

    article_id = str(article.id)
    title = article.title
    pdf_url = article.pdf_url
    # The sessions it was presented at stay; only the reference goes.
    pres_count = db.query(ConferenceArticle).filter(
        ConferenceArticle.article_id == article_id).delete()
    db.delete(article)
    db.commit()
    # The uploaded PDF goes with the article unless another one still
    # points at the same file (the row above is already gone, so any hit
    # is a different article).
    if pdf_url and not db.query(Article.id).filter(Article.pdf_url == pdf_url).first():
        remove_stored_pdf(pdf_url)
    # The delete entry must not retain the abstract or extracted text.
    record_change(db, "article", "delete", entity_id=article_id,
                  before={"id": article_id, "title": title})
    redact_field(db, article_id, "abstract")
    return pres_count


def regenerate_embeddings(db: Session, article: Article) -> bool:
    """Regenerate embeddings when title or abstract changes.

    Stores each chunk's vector as JSON text in ``documents.embedding``.
    Returns ``True`` when vectors were stored, ``False`` when semantic
    search is off / no embedder is available (no vectors written).
    """
    import json

    from models import Document
    from services.embedding_service import get_embedder

    try:
        embedder = get_embedder()
        if embedder is None:
            return False

        embeddings = embedder.embed_article(article.title, article.abstract)

        # Delete old embeddings only after new ones are computed, so a
        # failure mid-way does not leave the article without vectors.
        db.query(Document).filter(Document.article_id == article.id).delete()
        for i, (chunk_text, embedding) in enumerate(embeddings):
            doc = Document(
                id=str(uuid.uuid4()),
                article_id=article.id,
                chunk_text=chunk_text,
                chunk_index=i,
                embedding=json.dumps([float(v) for v in embedding]),
            )
            db.add(doc)
        db.commit()
        return True
    except Exception:
        db.rollback()
        return False


def check_duplicates(db: Session, title: str):
    """Fuzzy match articles by title: the share of letters in the same order."""
    from rapidfuzz.distance import Indel

    from crud.presentations import history

    all_articles = db.query(Article).all()
    matches = []
    for article in all_articles:
        similarity = Indel.normalized_similarity(title, article.title)
        matches.append({
            "id": str(article.id),
            "title": article.title,
            "similarity": round(similarity, 2),
            "prior_presentations": [
                {"fellow_name": p["fellow_name"], "date": p["date"].isoformat()}
                for p in history(article)
            ],
        })

    # Sort by similarity descending
    matches.sort(key=lambda x: x["similarity"], reverse=True)

    warning = None
    for m in matches:
        if m["similarity"] > 0.85 and m["prior_presentations"]:
            warning = f"Similar article found with {len(m['prior_presentations'])} prior presentation{'s' if len(m['prior_presentations']) > 1 else ''}"
            break

    return {"matches": matches, "warning": warning}
