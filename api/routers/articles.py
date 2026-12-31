import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from crud import articles as crud_articles
from crud import labels as crud_labels
from crud import presentations as crud_presentations
from database import get_db
from models import Article, Label
from schemas import (
    ArticleDeleteResponse,
    ArticleDetailResponse,
    ArticleListResponse,
    ArticleResponse,
    ArticleUpdateRequest,
    ArticleUpdateResponse,
    DedupCheckResponse,
    DOIResolutionResponse,
    LabelResponse,
    MAX_OFFSET,
    SimilarArticleResponse,
    UploadPreviewResponse,
)
from services import phi_guard, upload_limits
from services.access_policy import request_role
from services.auth_service import CHIEF
from services.auto_labeler import auto_label_article
from services.crossref import CrossrefService
from services.phi_guard import IdentifierText
from services.pdf_worker import PdfBusy, PdfRejected, PdfUnreadable, inspect_pdf
from services.uploads import discard, publish, purge_abandoned, receive_pdf

router = APIRouter()


def _article_labels_to_response(article) -> list[LabelResponse]:
    """Convert an article's labels relationship to a list of LabelResponse."""
    result = []
    for al in article.labels:
        label = al.label
        if label:
            result.append(LabelResponse(
                id=str(label.id),
                name=label.name,
                label_type=label.label_type,
                color=label.color,
                article_count=0,
            ))
    return result


@router.get("", response_model=ArticleListResponse)
def get_articles(
    status: str | None = Query(None),
    pool: str | None = Query(None),
    search: IdentifierText | None = Query(None),
    label_ids: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, le=MAX_OFFSET),
    db: Session = Depends(get_db),
):
    # Treat "all" as no filter
    if pool == "all":
        pool = None
    
    # Parse comma-separated label_ids
    filter_label_ids = None
    if label_ids:
        filter_label_ids = [lid.strip() for lid in label_ids.split(",") if lid.strip()]
    
    total, articles = crud_articles.list_articles(db, status, pool, search, limit, offset, filter_label_ids)
    result = []
    for article in articles:
        presentation_count = len(crud_presentations.history(article))
        labels_list = _article_labels_to_response(article)
        result.append(ArticleResponse(
            id=str(article.id),
            title=article.title,
            abstract=article.abstract,
            doi=article.doi,
            pdf_url=article.pdf_url,
            is_recommended=article.is_recommended,
            is_required=article.is_required,
            status=article.status,
            created_at=article.created_at,
            updated_at=article.updated_at,
            presentation_count=presentation_count,
            labels=labels_list,
        ))
    return ArticleListResponse(total=total, limit=limit, offset=offset, articles=result)


@router.get("/from-doi", response_model=DOIResolutionResponse)
def resolve_doi(
    doi: str = Query(..., max_length=300),
):
    """Resolve article metadata from a DOI via Crossref."""
    # FastAPI skips annotated validators on required Query params.
    phi_guard.require_clean(doi, phi_guard.IDENTIFIERS)
    service = CrossrefService()
    data = service.resolve_doi(doi)
    if not data or not data.get("title"):
        raise HTTPException(status_code=404, detail="DOI not found or no metadata available")
    
    return DOIResolutionResponse(
        title=data["title"],
        abstract=data.get("abstract", ""),
        doi=data.get("doi", doi),
        journal=data.get("journal"),
        authors=data.get("authors", []),
        published_date=data.get("published_date"),
    )


@router.get("/check", response_model=DedupCheckResponse)
def check_duplicate(
    title: str = Query(..., max_length=1000),
    db: Session = Depends(get_db),
):
    # FastAPI skips annotated validators on required Query params.
    phi_guard.require_clean(title, phi_guard.IDENTIFIERS)
    result = crud_articles.check_duplicates(db, title)
    return result


@router.get("/{article_id}", response_model=ArticleDetailResponse)
def get_article(
    article_id: str,
    db: Session = Depends(get_db),
):
    article = crud_articles.get_article(db, article_id)
    if not article:
        raise HTTPException(status_code=404, detail="Article not found")

    presentations = crud_presentations.history(article)
    similar_articles = find_similar(db, article, limit=5)
    labels_list = _article_labels_to_response(article)

    return ArticleDetailResponse(
        id=str(article.id),
        title=article.title,
        abstract=article.abstract,
        doi=article.doi,
        pdf_url=article.pdf_url,
        is_recommended=article.is_recommended,
        is_required=article.is_required,
        status=article.status,
        created_at=article.created_at,
        updated_at=article.updated_at,
        presentations=presentations,
        similar_articles=similar_articles,
        labels=labels_list,
    )


@router.put("/{article_id}", response_model=ArticleUpdateResponse)
def update_article(
    article_id: str,
    update_data: ArticleUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    is_new = False
    try:
        uuid.UUID(article_id)
    except ValueError:
        is_new = True

    article = None
    if not is_new:
        article = crud_articles.get_article(db, article_id)

    data = {
        key: value
        for key, value in update_data.model_dump(exclude_unset=True).items()
        if value is not None or key in crud_articles.CLEARABLE_FIELDS
    }
    label_ids = data.pop("label_ids", None)
    label_names = data.pop("label_names", None)

    if label_ids:
        known_ids = db.query(Label.id).filter(Label.id.in_(label_ids)).count()
        if known_ids != len(set(label_ids)):
            raise HTTPException(status_code=404, detail="Label not found")

    # Unknown names become new labels below, which only a chief may create.
    if label_names and request_role(request) != CHIEF:
        known = {name for (name,) in db.query(Label.name).filter(Label.name.in_(label_names))}
        if set(label_names) - known:
            raise HTTPException(status_code=403, detail="Only a chief can create labels")

    if not article:
        if "title" not in data or "abstract" not in data:
            raise HTTPException(status_code=400, detail="Title and abstract are required for new articles")
        # Use the URL path ID if it's a valid UUID
        if is_new:
            article = crud_articles.create_article(db, **data)
        else:
            article = crud_articles.create_article(db, id=article_id, **data)
    else:
        article = crud_articles.update_article(db, article, data)

    # Handle label_ids
    if label_ids is not None:
        crud_labels.set_article_labels(db, article.id, label_ids)

    # Handle label_names (create if needed, then assign)
    if label_names:
        for name in label_names:
            label = db.query(Label).filter(Label.name == name).first()
            if not label:
                label = crud_labels.create_label(db, name)
            crud_labels.add_label_to_article(db, article.id, label.id, source="manual")

    # Regenerate embeddings if title or abstract changed
    embeddings_regenerated = False
    if "title" in data or "abstract" in data:
        embeddings_regenerated = crud_articles.regenerate_embeddings(db, article)

    # Run AI auto-labeling if this is a new article or title/abstract changed
    if "title" in data or "abstract" in data:
        try:
            auto_label_article(db, article)
        except Exception:
            pass

    return ArticleUpdateResponse(
        id=str(article.id),
        message="Article updated",
        embeddings_regenerated=embeddings_regenerated,
    )


@router.delete("/{article_id}", response_model=ArticleDeleteResponse)
def delete_article(
    article_id: str,
    db: Session = Depends(get_db),
):
    article = crud_articles.get_article(db, article_id)
    if not article:
        raise HTTPException(status_code=404, detail="Article not found")

    pres_count = crud_articles.delete_article(db, article)
    return ArticleDeleteResponse(message="Article deleted", deleted_presentation_count=pres_count)


@router.post("/upload", response_model=UploadPreviewResponse)
def upload_article(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    # Uploaded file names are user-authored text: strict PHI tier.
    phi_guard.require_clean(file.filename, phi_guard.STRICT)
    purge_abandoned(db)
    limits = upload_limits.current(db)
    db.commit()  # hold no database connection while the PDF is read
    part = receive_pdf(file, limits)
    try:
        # Identifiers tier on the whole document (never blocks DOIs or dates).
        found = inspect_pdf(part)
        size_bytes = part.stat().st_size
    except PdfRejected as error:
        discard(part)
        status = 400 if isinstance(error, PdfUnreadable) else 422
        raise HTTPException(status_code=status, detail=str(error))
    except PdfBusy:
        discard(part)
        raise HTTPException(status_code=503, detail="Other PDFs are being read. Try again shortly")
    except BaseException:
        discard(part)
        raise

    stored_name = publish(part)
    pdf_url = f"/api/files/{stored_name}"

    from services.audit import record_change

    record_change(db, "upload", "create", after={
        "filename": stored_name,
        "file_type": "pdf",
        "pdf_url": pdf_url,
        "size_bytes": size_bytes,
    })

    return UploadPreviewResponse(
        title=found["title"],
        abstract=found["abstract"],
        doi=found["doi"],
        pdf_url=pdf_url,
        status="proposed",
        extracted_at=datetime.utcnow(),
        needs_review=True,
    )


class ArticleLabelRequest(BaseModel):
    label_ids: list[str] = Field(max_length=100)


@router.post("/{article_id}/labels", response_model=list[LabelResponse])
def add_labels_to_article(
    article_id: str,
    request: ArticleLabelRequest,
    db: Session = Depends(get_db),
):
    article = crud_articles.get_article(db, article_id)
    if not article:
        raise HTTPException(status_code=404, detail="Article not found")

    for label_id in request.label_ids:
        label = crud_labels.get_label(db, label_id)
        if not label:
            raise HTTPException(status_code=404, detail=f"Label {label_id} not found")
        crud_labels.add_label_to_article(db, article_id, label_id, source="manual")

    db.refresh(article)
    return _article_labels_to_response(article)


@router.delete("/{article_id}/labels/{label_id}")
def remove_label_from_article(
    article_id: str,
    label_id: str,
    db: Session = Depends(get_db),
):
    article = crud_articles.get_article(db, article_id)
    if not article:
        raise HTTPException(status_code=404, detail="Article not found")

    crud_labels.remove_label_from_article(db, article_id, label_id)
    return {"message": "Label removed"}


def find_similar(db: Session, article: Article, limit: int = 5) -> list[SimilarArticleResponse]:
    """Find similar articles by cosine similarity of stored document vectors.

    Compares the article's own chunk vectors against every other article's
    stored chunk vectors (best chunk pair per article). Returns [] when no
    embedder is available or no vectors are stored yet.
    """
    import json

    from services.embedding_service import cosine_similarity, get_embedder

    try:
        embedder = get_embedder()
        if embedder is None:
            return []

        own_rows = db.execute(
            text("SELECT embedding FROM documents WHERE article_id = :aid AND embedding IS NOT NULL"),
            {"aid": str(article.id)},
        ).fetchall()
        own_vectors = [json.loads(r[0]) for r in own_rows]
        if not own_vectors:
            # No stored vectors yet: embed the article on the fly.
            _, own_vectors = zip(*embedder.embed_article(article.title, article.abstract))
            own_vectors = [list(v) for v in own_vectors]

        other_rows = db.execute(
            text("""
                SELECT d.article_id, a.title, d.embedding
                FROM documents d
                JOIN articles a ON a.id = d.article_id
                WHERE d.article_id != :aid AND d.embedding IS NOT NULL
            """),
            {"aid": str(article.id)},
        ).fetchall()

        best: dict[str, tuple[float, str]] = {}
        for other_id, title, embedding_json in other_rows:
            try:
                vector = json.loads(embedding_json)
            except (TypeError, ValueError):
                continue
            similarity = max(cosine_similarity(q, vector) for q in own_vectors)
            current = best.get(other_id)
            if current is None or similarity > current[0]:
                best[other_id] = (similarity, title)

        ranked = sorted(best.items(), key=lambda kv: kv[1][0], reverse=True)[:limit]
        return [
            SimilarArticleResponse(
                id=str(other_id),
                title=title,
                similarity=round(float(similarity), 2),
            )
            for other_id, (similarity, title) in ranked
        ]
    except Exception:
        return []
