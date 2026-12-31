from datetime import datetime
from sqlalchemy.orm import Session

from models import Label, ArticleLabel
from services.specialty_sets import starter_sets

# Distinct colors for system labels
_LABEL_COLORS = [
    "#FF5722", "#E91E63", "#9C27B0", "#673AB7", "#3F51B5",
    "#2196F3", "#03A9F4", "#00BCD4", "#009688", "#4CAF50",
    "#8BC34A", "#CDDC39", "#FFEB3B", "#FFC107", "#FF9800",
    "#795548", "#607D8B", "#F44336", "#FF6F00", "#1B5E20",
    "#4A148C",
]


def apply_starter_set(db: Session, name: str) -> tuple[list[str], list[str]]:
    """Add the labels of a set in ``services/specialty_sets.py`` that are missing.
    Never deletes any, so an install keeps whatever labels it already has.

    Returns ``(added, skipped)``: the names created and the names that were
    already present, so the caller can report what changed.
    """
    added: list[str] = []
    skipped: list[str] = []
    present = {known.lower() for (known,) in db.query(Label.name)}
    for i, label_name in enumerate(starter_sets()[name]):
        if label_name.lower() not in present:
            color = _LABEL_COLORS[i % len(_LABEL_COLORS)]
            db.add(Label(name=label_name, label_type="system", color=color))
            added.append(label_name)
        else:
            skipped.append(label_name)
    db.commit()
    return added, skipped


def list_labels(
    db: Session,
    label_type: str | None = None,
    search: str | None = None,
):
    query = db.query(Label)
    if label_type:
        query = query.filter(Label.label_type == label_type)
    if search:
        query = query.filter(Label.name.ilike(f"%{search}%"))
    return query.order_by(Label.label_type.desc(), Label.name.asc()).all()


def get_label(db: Session, label_id: str):
    return db.query(Label).filter(Label.id == label_id).first()


def create_label(db: Session, name: str, color: str | None = None) -> Label:
    existing = db.query(Label).filter(Label.name == name).first()
    if existing:
        return existing
    label = Label(name=name, label_type="custom", color=color)
    db.add(label)
    db.commit()
    db.refresh(label)
    from services.audit import record_change

    record_change(db, "label", "create", after=label)
    return label


def update_label(db: Session, label: Label, name: str | None = None, color: str | None = None):
    from services.audit import _serialize, record_change

    before = _serialize(label)
    if name is not None:
        label.name = name
    if color is not None:
        label.color = color
    db.commit()
    db.refresh(label)
    record_change(db, "label", "update", entity_id=label.id, before=before, after=label)
    return label


def delete_labels(db: Session, label_ids: list[str]) -> int:
    """Delete labels of any kind and take them off every article; the articles
    stay. All or nothing, with one audit entry per label. Returns how many of
    the ids there were."""
    from services.audit import _serialize, record_changes

    labels = db.query(Label).filter(Label.id.in_(label_ids)).all()
    changes = [(label.id, _serialize(label), None) for label in labels]
    for label in labels:
        db.delete(label)
    db.commit()
    record_changes(db, "label", "delete", changes)
    return len(changes)


def add_label_to_article(db: Session, article_id: str, label_id: str, source: str = "manual"):
    existing = db.query(ArticleLabel).filter_by(article_id=article_id, label_id=label_id).first()
    if not existing:
        from services.audit import record_change

        al = ArticleLabel(article_id=article_id, label_id=label_id, source=source)
        db.add(al)
        db.commit()
        record_change(db, "article_label", "create", entity_id=article_id,
                      after={"article_id": article_id, "label_id": label_id, "source": source})


def remove_label_from_article(db: Session, article_id: str, label_id: str):
    from services.audit import record_change

    # (article_id, label_id) is the composite PK, so at most one row matches.
    row = db.query(ArticleLabel).filter_by(article_id=article_id, label_id=label_id).first()
    source = row.source if row is not None else None
    db.query(ArticleLabel).filter_by(article_id=article_id, label_id=label_id).delete()
    db.commit()
    if row is not None:
        record_change(
            db,
            "article_label",
            "delete",
            entity_id=article_id,
            before={"article_id": article_id, "label_id": label_id, "source": source},
        )


def get_article_label_ids(db: Session, article_id: str) -> list[str]:
    results = db.query(ArticleLabel.label_id).filter(ArticleLabel.article_id == article_id).all()
    return [r[0] for r in results]


def set_article_labels(db: Session, article_id: str, label_ids: list[str]):
    """Replace all labels for an article with the given set."""
    current_ids = get_article_label_ids(db, article_id)
    for cid in current_ids:
        if cid not in label_ids:
            remove_label_from_article(db, article_id, cid)
    for lid in label_ids:
        if lid not in current_ids:
            add_label_to_article(db, article_id, lid, source="manual")


def get_labels_with_counts(db: Session) -> list[dict]:
    from sqlalchemy import func
    results = (
        db.query(Label, func.count(ArticleLabel.article_id).label("count"))
        .outerjoin(ArticleLabel, Label.id == ArticleLabel.label_id)
        .group_by(Label.id)
        .order_by(Label.label_type.desc(), Label.name.asc())
        .all()
    )
    return [
        {
            "id": str(r.Label.id),
            "name": r.Label.name,
            "label_type": r.Label.label_type,
            "color": r.Label.color,
            "count": r.count,
        }
        for r in results
    ]


def suggest_labels(db: Session, query: str) -> list[dict]:
    """Return labels whose name contains the query string (case-insensitive)."""
    results = db.query(Label).filter(Label.name.ilike(f"%{query}%")).limit(10).all()
    return [{"id": str(r.id), "name": r.name, "color": r.color} for r in results]
