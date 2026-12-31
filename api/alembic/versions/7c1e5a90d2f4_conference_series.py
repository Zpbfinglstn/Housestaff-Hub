"""conference series; copies presentations and events into them

Every presentation and event is copied to a session with the same id:

- presentations and journal-club events: series "Journal Club"
- M&M, didactic and board review events: one series per kind
- meetings and "other" events entered more than once under the same title: a
  series of that name; single ones, and every deadline, stay on their own
- a presentation and a journal-club event on the same day, one of each and not
  naming different presenters, were one meeting entered twice: they become one
  session, with the id of the event

Presenters are matched to the people list by name; a name that is not on it is
kept as text. No series gets a rule: the dates stay exactly as entered.

The old tables are only read. They stay as a fallback (models.LEGACY_TABLES).

Revision ID: 7c1e5a90d2f4
Revises: 05331491353b
Create Date: 2026-12-29 12:00:00

"""
import uuid
from collections import Counter, defaultdict
from datetime import datetime

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '7c1e5a90d2f4'
down_revision = '05331491353b'
branch_labels = None
depends_on = None

# Written out here, not imported: a migration must not change when the app does.
# kind: (template, name, color, trainees edit topic and articles). Dates and
# presenters are for the chief, who can open them to trainees afterwards.
_KIND_SERIES = {
    'journal_club': ('journal_club', 'Journal Club', '#2563EB', True),
    'mm': ('mm', 'Morbidity and Mortality', '#DC2626', False),
    'didactic': ('didactic', 'Didactics', '#0891B2', False),
    'board_review': ('board_review', 'Board Review', '#059669', False),
}
_TITLE_SERIES = {
    'meeting': ('research_meeting', '#4F46E5'),
    'other': ('blank', '#475569'),
}


def _create_tables() -> None:
    op.create_table('conference_series',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.Text(), nullable=False),
    sa.Column('template', sa.String(length=30), nullable=False),
    sa.Column('color', sa.String(length=7), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('start_time', sa.Time(), nullable=True),
    sa.Column('location', sa.Text(), nullable=True),
    sa.Column('recurrence', sa.String(length=10), nullable=False),
    sa.Column('interval_weeks', sa.Integer(), nullable=False),
    sa.Column('weekday', sa.Integer(), nullable=True),
    sa.Column('month_week', sa.Integer(), nullable=True),
    sa.Column('start_date', sa.Date(), nullable=True),
    sa.Column('end_date', sa.Date(), nullable=True),
    sa.Column('presenters_per_session', sa.Integer(), nullable=False),
    sa.Column('eligible_levels', sa.Text(), nullable=False),
    sa.Column('trainees_can_edit', sa.Boolean(), nullable=False),
    sa.Column('trainees_can_schedule', sa.Boolean(), nullable=False),
    sa.Column('articles_enabled', sa.Boolean(), nullable=False),
    sa.Column('archived', sa.Boolean(), nullable=False),
    sa.Column('skipped_dates', sa.Text(), nullable=False),
    sa.Column('generated_through', sa.Date(), nullable=True),
    sa.Column('created_at', sa.TIMESTAMP(timezone=True), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.CheckConstraint("recurrence IN ('none', 'weekly', 'monthly')", name='check_conference_recurrence'),
    sa.CheckConstraint('interval_weeks BETWEEN 1 AND 12', name='check_conference_interval'),
    sa.CheckConstraint("recurrence = 'none' OR (start_date IS NOT NULL AND weekday IS NOT NULL)", name='check_conference_rule'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('name')
    )
    op.create_table('conference_sessions',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('series_id', sa.String(length=36), nullable=True),
    sa.Column('kind', sa.String(length=20), nullable=True),
    sa.Column('date', sa.Date(), nullable=False),
    sa.Column('slot_date', sa.Date(), nullable=True),
    sa.Column('start_time', sa.Time(), nullable=True),
    sa.Column('location', sa.Text(), nullable=True),
    sa.Column('title', sa.Text(), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.TIMESTAMP(timezone=True), nullable=False),
    sa.Column('updated_at', sa.TIMESTAMP(timezone=True), nullable=True),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.CheckConstraint("status IN ('scheduled', 'cancelled')", name='check_conference_status'),
    sa.CheckConstraint("kind IN ('meeting', 'deadline', 'other')", name='check_conference_kind'),
    sa.CheckConstraint('(series_id IS NULL) = (kind IS NOT NULL)', name='check_conference_owner'),
    sa.ForeignKeyConstraint(['series_id'], ['conference_series.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('series_id', 'slot_date', name='uq_conference_session_slot')
    )
    op.create_index(op.f('ix_conference_sessions_date'), 'conference_sessions', ['date'], unique=False)
    op.create_index(op.f('ix_conference_sessions_series_id'), 'conference_sessions', ['series_id'], unique=False)
    op.create_table('conference_presenters',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('session_id', sa.String(length=36), nullable=False),
    sa.Column('fellow_id', sa.String(length=36), nullable=True),
    sa.Column('name', sa.Text(), nullable=True),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.CheckConstraint('fellow_id IS NOT NULL OR name IS NOT NULL', name='check_conference_presenter_known'),
    sa.ForeignKeyConstraint(['session_id'], ['conference_sessions.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['fellow_id'], ['fellows.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('session_id', 'fellow_id', name='uq_conference_presenter')
    )
    op.create_index(op.f('ix_conference_presenters_fellow_id'), 'conference_presenters', ['fellow_id'], unique=False)
    op.create_table('conference_links',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('session_id', sa.String(length=36), nullable=False),
    sa.Column('title', sa.Text(), nullable=False),
    sa.Column('url', sa.Text(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['session_id'], ['conference_sessions.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_conference_links_session_id'), 'conference_links', ['session_id'], unique=False)
    op.create_table('conference_session_articles',
    sa.Column('session_id', sa.String(length=36), nullable=False),
    sa.Column('article_id', sa.String(length=36), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['session_id'], ['conference_sessions.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['article_id'], ['articles.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('session_id', 'article_id')
    )
    op.create_index(op.f('ix_conference_session_articles_article_id'), 'conference_session_articles', ['article_id'], unique=False)
    op.create_table('conference_pushes',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('series_id', sa.String(length=36), nullable=False),
    sa.Column('from_date', sa.Date(), nullable=False),
    sa.Column('new_date', sa.Date(), nullable=True),
    sa.Column('moved_count', sa.Integer(), nullable=False),
    sa.Column('snapshot_json', sa.Text(), nullable=False),
    sa.Column('undone_at', sa.TIMESTAMP(timezone=True), nullable=True),
    sa.Column('created_at', sa.TIMESTAMP(timezone=True), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['series_id'], ['conference_series.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_conference_pushes_series_id'), 'conference_pushes', ['series_id'], unique=False)


def _key(text: str) -> str:
    return ' '.join(text.split()).casefold()


def _shared(rows, column):
    """The value every row agrees on, else nothing."""
    values = {row[column] for row in rows}
    return values.pop() if len(values) == 1 else None


def _copy(bind) -> None:
    tables = sa.MetaData()
    (presentations, events, fellows, series_table, session_table, presenter_table,
     article_table) = (
        sa.Table(name, tables, autoload_with=bind) for name in (
            'presentations', 'events', 'fellows', 'conference_series', 'conference_sessions',
            'conference_presenters', 'conference_session_articles'))

    people = {row.name: row.id for row in bind.execute(sa.select(fellows.c.id, fellows.c.name))}
    spellings = Counter(_key(name) for name in people)
    by_key = {_key(name): id_ for name, id_ in people.items() if spellings[_key(name)] == 1}

    def who(name):
        """``(person id, None)``, or ``(None, name)`` when nobody has that name."""
        person = people.get(name) or by_key.get(_key(name))
        return (person, None) if person else (None, name)

    event_rows = [dict(row) for row in bind.execute(
        sa.select(events).order_by(events.c.date, events.c.created_at, events.c.id)).mappings()]
    talk_rows = [dict(row) for row in bind.execute(
        sa.select(presentations).order_by(
            presentations.c.date, presentations.c.assigned_at, presentations.c.id)).mappings()]

    now = datetime.utcnow()
    names = set()

    def add_series(template, name, color, rows, trainees=False):
        base = name = ' '.join(name.split())[:100] or 'Conference'
        number = 2
        while _key(name) in names:
            name, number = f'{base} ({number})', number + 1
        names.add(_key(name))
        presented = any(row['presenter_fellow_id'] for row in rows)
        series_id = str(uuid.uuid4())
        bind.execute(series_table.insert().values(
            id=series_id, name=name, template=template, color=color,
            start_time=_shared(rows, 'start_time'), location=_shared(rows, 'location'),
            recurrence='none', interval_weeks=1,
            presenters_per_session=1 if trainees or presented else 0, eligible_levels='[]',
            trainees_can_edit=trainees, trainees_can_schedule=False, articles_enabled=trainees,
            archived=False, skipped_dates='[]', created_at=now, version=1))
        return series_id

    by_kind = defaultdict(list)
    for row in event_rows:
        by_kind[row['kind']].append(row)
    series_of = {}  # event id: series id
    club = None
    for kind, (template, name, color, trainees) in _KIND_SERIES.items():
        rows = by_kind[kind]
        if not rows and not (kind == 'journal_club' and talk_rows):
            continue
        series_id = add_series(template, name, color, rows, trainees)
        club = series_id if kind == 'journal_club' else club
        series_of.update({row['id']: series_id for row in rows})
    for kind, (template, color) in _TITLE_SERIES.items():
        by_title = defaultdict(list)
        for row in by_kind[kind]:
            by_title[_key(row['title'])].append(row)
        for rows in by_title.values():
            if len(rows) > 1:
                series_id = add_series(template, rows[0]['title'], color, rows)
                series_of.update({row['id']: series_id for row in rows})

    def add_session(row_id, series_id, kind, presenter, article_id, **values):
        bind.execute(session_table.insert().values(
            id=row_id, series_id=series_id, kind=None if series_id else kind,
            status='scheduled', version=1, **values))
        if presenter != (None, None):
            bind.execute(presenter_table.insert().values(
                id=str(uuid.uuid4()), session_id=row_id, position=0,
                fellow_id=presenter[0], name=presenter[1]))
        if article_id:
            bind.execute(article_table.insert().values(
                session_id=row_id, article_id=article_id, position=0))

    talks, clubs = defaultdict(list), defaultdict(list)
    for row in talk_rows:
        talks[row['date']].append(row)
    for row in by_kind['journal_club']:
        clubs[row['date']].append(row)
    merged = {}  # event id: presentation
    for day, rows in talks.items():
        if len(rows) == 1 and len(clubs[day]) == 1:
            presenter = clubs[day][0]['presenter_fellow_id']
            if presenter is None or presenter == who(rows[0]['fellow_name'])[0]:
                merged[clubs[day][0]['id']] = rows[0]

    for row in event_rows:
        talk = merged.get(row['id'])
        add_session(
            row['id'], series_of.get(row['id']), row['kind'],
            who(talk['fellow_name']) if talk else (row['presenter_fellow_id'], None),
            talk and talk['article_id'],
            date=row['date'], start_time=row['start_time'], location=row['location'],
            title=row['title'], note=row['note'], created_at=row['created_at'],
            updated_at=talk and (talk['swapped_at'] or talk['assigned_at']))
    done = {talk['id'] for talk in merged.values()}
    for row in talk_rows:
        if row['id'] not in done:
            add_session(
                row['id'], club, None, who(row['fellow_name']), row['article_id'],
                date=row['date'], created_at=row['assigned_at'], updated_at=row['swapped_at'])

    copied = bind.execute(sa.select(sa.func.count()).select_from(session_table)).scalar_one()
    if copied != len(event_rows) + len(talk_rows) - len(merged):
        raise RuntimeError('not every event and presentation was copied')


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == 'sqlite' and not bind.connection.dbapi_connection.in_transaction:
        # The driver would commit every CREATE on its own, and a failure in
        # between would leave a database that can never be upgraded again.
        bind.exec_driver_sql('BEGIN IMMEDIATE')
    _create_tables()
    _copy(bind)


def downgrade() -> None:
    """Back to the old tables, as they were at the upgrade. Later changes are lost."""
    for table in ('conference_pushes', 'conference_session_articles', 'conference_links',
                  'conference_presenters', 'conference_sessions', 'conference_series'):
        op.drop_table(table)
