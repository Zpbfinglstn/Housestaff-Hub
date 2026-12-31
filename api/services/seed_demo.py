"""Sample data for Demo Mode and for ``python -m manage seed-demo``.

Fictional only, and something on every page: people, rotations, three months of
call through the real auto-fill logic, covers, requests, conferences, a library with
a small PDF and two summaries written by hand, projects, announcements and shared
documents. All dates are relative to today. Refuses to run on a database that
already has fellows. All text is in the tables below and is checked against the
strict PHI tier before anything is written.
"""

import uuid
from datetime import date, datetime, time, timedelta

from sqlalchemy.orm import Session

from models import (
    Announcement,
    Article,
    ArticleSummary,
    CallShift,
    DocumentFile,
    DocumentFolder,
    Fellow,
    Label,
    Project,
)
from services import call_logic, clock, phi_guard, storage, text_pdf
from services.conference_templates import BY_KEY, with_words

DEMO_FELLOWS = [
    "Avery Faux",
    "Blake Mock",
    "Casey Pretend",
    "Dana Standin",
    "Emerson Substitute",
    "Franklin Example",
]
DEMO_FACULTY = ["Gray Fictional", "Harper Fictional"]
# Rotation, morning, afternoon.
DEMO_ROTATIONS = [
    ("Demo Wards", "Demo Ward rounds", "Demo Ward work"),
    ("Demo Procedures", "Demo Procedures", "Demo Clinic"),
    ("Demo Clinic", "Demo Clinic", "Demo Phone visits"),
    ("Demo Consults", "Demo Consults", "Demo Teaching"),
    ("Demo Research", "Demo Research", None),
]
EXEMPT_ROTATION = "Demo Research"
# Name, color, levels.
GROUPS = [("Demo Juniors", "#0891B2", [1]), ("Demo Seniors", "#7C3AED", [3])]

LECTURES = ["Demo lecture: reading a chest film", "Demo lecture: acid and base",
            "Demo lecture: how to give feedback", "Demo lecture: writing a good consult",
            "Demo lecture: sepsis in the first hour"]
CASE_REVIEWS = ["Fictional case review: a delayed result", "Fictional case review: handoffs"]
ROOMS = ["Demo Conference Room", "Demo Hall", "Demo Library Room"]
LINKS = [{"title": "Demo slides", "url": "https://example.org/demo-slides"},
         {"title": "Demo reading list", "url": "https://example.org/demo-reading"}]
NOTES = {
    "club": "Fictional demo event. Please read the article before we meet.",
    "cancelled": "Cancelled in the demo: the room is not available.",
    "deadline": "Demo Deadline: abstracts for the research day",
    "meeting": "Demo program meeting",
    "research": "Demo project updates",
    "vacation": "Demo vacation",
    "congress": "Demo congress",
    "course": "Demo course",
    "swap": "Demo swap: a family event",
    "give_away": "Demo: looking for somebody to take this one",
    "rather_not": "Demo: a concert",
    "cover": "Demo cover",
}

ARTICLES = [
    {"title": "A Study of Nothing in Particular: Early Rounds and Length of Stay",
     "abstract": "Background: Whether earlier ward rounds shorten a hospital stay is not known. "
                 "Methods: In this made-up trial, 400 imaginary adults with heart failure were "
                 "assigned to rounds at 7 or at 10 in the morning. The outcome was the length of "
                 "stay. Results: The mean stay was 4.1 days with early and 4.6 days with late "
                 "rounds (difference 0.5 days). Readmissions did not differ. Conclusion: Early "
                 "rounds were followed by a slightly shorter stay. This text is fictional.",
     "is_required": True, "status": "assigned"},
    {"title": "Imaginary Clinical Tales: Pharmacist Calls After Discharge",
     "abstract": "Fictional abstract. 250 imaginary older adults received a call from a pharmacist "
                 "two days after discharge, or usual care. Medication errors were found in 12% "
                 "and 21%. The study was small and took place in one invented hospital.",
     "is_recommended": True, "status": "presented"},
    {"title": "The Great Placeholder Review: Fluids in Sepsis",
     "abstract": "Fictional review of 14 invented trials of fluid volume in sepsis. Mortality was "
                 "similar with restrictive and liberal fluids. The certainty was low.",
     "is_required": True, "status": "in_pool"},
    {"title": "Screening Reminders in a Made-Up Clinic",
     "abstract": "Fictional quality study. A reminder in the chart raised colorectal cancer "
                 "screening from 58% to 67% in an invented primary care clinic.",
     "is_recommended": True, "status": "in_pool"},
    {"title": "Sleep After Night Shifts: A Pretend Cohort",
     "abstract": "Fictional cohort of 90 invented residents. A fixed nap before the first night "
                 "shift was linked to better alertness. Nobody was blinded.",
     "status": "in_pool"},
]
# For the first article, which also has a PDF. Written by hand.
SUMMARIES = {
    "abstract": "This made-up trial asked whether earlier ward rounds shorten a hospital stay. 400 "
                "imaginary adults with heart failure were assigned to rounds at 7 or at 10. The "
                "mean stay was 4.1 days with early and 4.6 days with late rounds; readmissions did "
                "not differ. The abstract does not report blinding or the number of hospitals.",
    "article": "Question: Do earlier ward rounds shorten the stay of adults with heart failure?\n"
               "Design and patients: Randomized trial, 400 imaginary adults, one invented hospital.\n"
               "Main results: Mean stay 4.1 against 4.6 days. Readmissions were 14% and 15%.\n"
               "Limitations: One hospital, no blinding, and a difference of half a day.\n"
               "Take-home point: Early rounds may help a little; staffing matters more.",
}
SUMMARY_MODEL = ("sample text", "Demo, no AI was asked")
ARTICLE_TEXT = [
    "This article is fictional. It was made for the demo of Housestaff Hub.",
    "Introduction. Ward rounds decide what happens on a hospital day. Whether an earlier start "
    "shortens the stay is not known.",
    "Methods. 400 imaginary adults with heart failure in one invented hospital were assigned to "
    "rounds at 7 or at 10 in the morning. The outcome was the length of stay.",
    "Results. The mean stay was 4.1 days with early and 4.6 days with late rounds. Readmissions "
    "were 14% and 15%.",
    "Discussion. The difference was half a day. The staff knew the assignment, and there was only "
    "one hospital. Larger studies would be needed, if any of this were real.",
]

PROJECTS = [
    {"title": "Demo QI Project on Fake Metrics", "project_type": "qi", "stage": "analysis",
     "description": "Fictional project: fewer missed discharge calls.", "due": 30, "who": [0, 2],
     "irb_status": "not_required",
     "tasks": [("Collect the demo baseline", "done", -9), ("Draw the run chart", "doing", 6),
               ("Present the results", "todo", 24)]},
    {"title": "Demo Case Report Series", "project_type": "case_report", "stage": "writing",
     "description": "Three invented cases, one paper.", "due": 55, "who": [1],
     "irb_status": "exempt",
     "tasks": [("Write the first draft", "doing", 12), ("Ask a co-author to read it", "todo", 20)]},
    {"title": "Demo Survey on Night Float", "project_type": "prospective_study", "stage": "approvals",
     "description": "An invented survey about sleep and handoffs.", "due": 90, "who": [3, 4],
     "irb_status": "pending", "tasks": [("Answer the committee", "todo", 4)]},
    {"title": "Demo Chart Review of Placeholder Data", "project_type": "retrospective_study",
     "stage": "data_collection", "description": "Fictional review of two invented years.",
     "due": 70, "who": [5, 0], "irb_status": "approved",
     "tasks": [("Agree on the variables", "done", -20), ("Review the sample", "doing", 15)]},
    {"title": "Demo Idea: Better Sign-Out", "project_type": "qi", "stage": "idea",
     "description": "An idea that waits for a team.", "due": None, "who": [2],
     "irb_status": None, "tasks": []},
    {"title": "Demo Poster on Imaginary Outcomes", "project_type": "other", "stage": "submitted",
     "description": "Submitted to a meeting that does not exist.", "due": 21, "who": [4],
     "irb_status": "not_required", "tasks": [("Order the poster", "done", -3)]},
]

# Title, text, pinned, days until it expires.
ANNOUNCEMENTS = [
    ("Demo Program Update", "Welcome to the demo. Everything here is made up, so try anything: "
     "move a shift, approve a request, upload a file.", True, None),
    ("Demo Research Day", "Fictional announcement: abstracts are due in two weeks.", False, 14),
    ("Demo Expiring Notice", "This fictional notice expires soon.", False, 5),
]
RESOURCES = [
    ("Demo program handbook", "https://example.org/demo-handbook", "Program"),
    ("Demo on-call phone list", "https://example.org/demo-phones", "Call"),
    ("Demo wellness resources", "https://example.org/demo-wellness", "Program"),
]

_SCHEDULE_CSV = "\n".join(
    ["Block,Weeks,Service", *(f"{number},2,{name}" for number, (name, _, _)
                              in enumerate(DEMO_ROTATIONS, start=1))]) + "\n"
# Folder, the folder it is in, and its files: name and content. A list becomes a PDF.
FOLDERS = [
    ("Demo Schedules", None, {"Demo block schedule.csv": _SCHEDULE_CSV}),
    ("Demo Policies", None, {
        "Demo call policy.pdf": [
            "Demo call policy", "This document is fictional.",
            "1. Swaps go through the app, and the chief approves them.",
            "2. Whoever covers a shift gets one back.",
            "3. Time off is requested at least four weeks ahead."],
        "Demo dress code.txt": "Fictional policy.\nBadges are worn where people can see them.\n"}),
    ("Demo Teaching", None, {"Demo conference checklist.txt":
                             "Fictional checklist.\n- Slides linked\n- Room booked\n- Reminder sent\n"}),
    ("Demo Expectations", "Demo Teaching", {
        "Demo ward expectations.pdf": [
            "Demo ward expectations", "This document is fictional.",
            "Be on time, know your list, and ask early when you need help."]}),
]


class SeedRefused(RuntimeError):
    """The database is not empty; seed-demo only runs on a fresh one."""


def _texts(value) -> list[str]:
    """Every string in nested tables."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        value = [*value, *value.values()]
    return [text for item in value for text in _texts(item)] if isinstance(value, (list, tuple)) else []


def _check_demo_text() -> None:
    """Fail before writing anything if a demo string trips the PHI guard."""
    phi_guard.check_all(_texts([
        DEMO_FELLOWS, DEMO_FACULTY, DEMO_ROTATIONS, GROUPS, LECTURES, CASE_REVIEWS, ROOMS, LINKS,
        NOTES, ARTICLES, SUMMARIES, SUMMARY_MODEL, ARTICLE_TEXT, PROJECTS, ANNOUNCEMENTS, RESOURCES,
        FOLDERS]), phi_guard.STRICT)


def _days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=offset) for offset in range((end - start).days + 1)]


def seed_demo(db: Session, today: date | None = None) -> dict:
    """Populate a fresh database with fictional demo data; return a summary."""
    today = today or clock.today()
    # Anything a user may have entered, not only people: demo rows must never
    # be mixed into real ones.
    for content in (Fellow, Article, DocumentFile, DocumentFolder, Project, Announcement, CallShift):
        if db.query(content.id).first():
            raise SeedRefused("the app already has data; seed-demo only runs on an empty one")
    _check_demo_text()

    people = _seed_people(db)
    _seed_rotations(db, today)
    shifts = _seed_call(db, people, today)
    articles = _seed_library(db)
    _seed_conferences(db, people, articles, today)
    _seed_projects(db, people, today)
    _seed_notices(db, today)
    files = _seed_documents(db)

    from crud import conferences as crud_conferences
    from crud import requests as crud_requests

    return {
        "fellows": len(people),
        "shifts": len(shifts),
        "conferences": len(crud_conferences.list_series(db)),
        "sessions": len(crud_conferences.list_sessions(db)),
        "articles": len(articles),
        "projects": len(PROJECTS),
        "announcements": len(ANNOUNCEMENTS),
        "documents": files,
        "time_off": len(crud_requests.list_time_off(db)),
        "swaps": len(crud_requests.list_swap_requests(db)),
    }


# ── People and rotations ──────────────────────────────
def _seed_people(db: Session) -> list[Fellow]:
    """The fellows, two at each level."""
    from crud import call_pools as crud_pools
    from crud import fellows as crud_fellows
    from crud import settings as crud_settings

    people = [crud_fellows.create_fellow(db, name, training_year=place // 2 + 1)
              for place, name in enumerate(DEMO_FELLOWS)]
    for name in DEMO_FACULTY:
        crud_fellows.create_fellow(db, name, role="attending")
    crud_settings.set_setting(db, "final_training_level", "3")
    for name, color, levels in GROUPS:
        crud_pools.save_group(db, None, {"name": name, "color": color, "levels": levels})
    return people


def _seed_rotations(db: Session, today: date) -> None:
    """This month and the next, in blocks of two weeks."""
    from crud import call_rules as crud_rules
    from crud import rotations as crud_rotations

    first = today.replace(day=1)
    following = (first + timedelta(days=31)).replace(day=1)
    last = (following + timedelta(days=31)).replace(day=1) - timedelta(days=1)
    entries = []
    for day in _days(first, last):
        if day.weekday() >= 5:
            continue
        block = (day - first + timedelta(days=first.weekday())).days // 14
        for place, name in enumerate(DEMO_FELLOWS):
            rotation, am, pm = DEMO_ROTATIONS[(place + block) % len(DEMO_ROTATIONS)]
            entries.append({"date": day.isoformat(), "fellow_name": name, "rotation": rotation,
                            "am": am, "pm": pm})
    crud_rotations.replace_schedule(db, {
        "month_label": (f"{first:%B}{'' if first.year == last.year else f' {first.year}'}"
                        f" – {last:%B %Y}"),
        "years": sorted({first.year, last.year}),
        "start_date": first.isoformat(),
        "end_date": last.isoformat(),
        "fellows": DEMO_FELLOWS,
        "entries": entries,
    }, source_filename="seed-demo")
    crud_rules.update_rules(db, {"exempt_rotations": [
        {"name": EXEMPT_ROTATION, "exempt_weekdays": True, "exempt_weekends": False}]})


# ── Call and requests ─────────────────────────────────
def _seed_call(db: Session, people: list[Fellow], today: date) -> list[CallShift]:
    """Three months centred on today; the last of them is still a draft."""
    from crud import backup as crud_backup
    from crud import call as crud_call
    from crud import call_months as crud_months
    from crud import call_rules as crud_rules
    from crud import settings as crud_settings

    start, end = today - timedelta(days=45), today + timedelta(days=46)
    crud_call.seed_shift_types(db)
    for year in range(start.year, end.year + 1):
        crud_call.add_us_holidays(db, year)
    _time_off(db, people[4], today, -20, -16, "vacation", "vacation", decided=True)
    _time_off(db, people[5], today, 10, 12, "conference", "congress", decided=True)
    for place, offset in ((1, 16), (3, 22)):
        day = today + timedelta(days=offset)
        crud_rules.keep_preference(db, crud_rules.add_preference(
            db, fellow_id=people[place].id, start_date=day, end_date=day, note=NOTES["rather_not"]))

    # What is over was entered some time ago; the rest is one run of auto-fill.
    past = _fill_call(db, people, start, today - timedelta(days=1), run=False)
    future = _fill_call(db, people, today, end, run=True)
    crud_months.set_status(db, end.year, end.month, "draft")
    crud_settings.set_setting(db, "backup_enabled", "true")
    crud_backup.fill_range(db, today - timedelta(days=14), end)

    _time_off(db, people[2], today, 5, 7, "vacation", "vacation")
    _time_off(db, people[0], today, 25, 26, "interview", "course")
    _covers(db, people, past)
    _swaps(db, people, [shift for shift in future if shift.date > today])
    return past + future


def _time_off(db, person, today, first, last, kind, note, decided=False) -> None:
    from crud import requests as crud_requests

    row = crud_requests.create_time_off(
        db, fellow_id=person.id, start_date=today + timedelta(days=first),
        end_date=today + timedelta(days=last), kind=kind, note=NOTES[note])
    if decided:
        crud_requests.decide_time_off(db, row, status="approved", decided_at=datetime.utcnow())


def _fill_call(db: Session, people: list[Fellow], start: date, end: date, *,
               run: bool) -> list[CallShift]:
    from crud import call as crud_call
    from crud import requests as crud_requests
    from services import call_context

    types = {row.key: row for row in crud_call.list_shift_types(db) if row.active}
    time_off = frozenset(crud_requests.approved_unavailable(db, start, end))
    year = call_logic.academic_year(start)[0]
    blocks = call_context.rotation_blocks(db, year, end)
    plan = [
        (row["date"], row["shift_type_key"], row["fellow_id"])
        for row in call_logic.compute_autofill(
            start, end,
            [{"key": row.key, "weight": row.weight, "days": row.days} for row in types.values()],
            [str(person.id) for person in people],
            crud_call.shift_facts(db, year, start - timedelta(days=1)), [],
            crud_call.holiday_dates(db), crud_call.weights_map(db),
            unavailable=time_off | blocks.no_call, exempt=blocks.exempt,
            make_up_exempt=blocks.make_up_exempt)["assignments"]]
    rows = [{"date": day, "shift_type_id": types[key].id, "fellow_id": person_id}
            for day, key, person_id in plan]
    if not run:
        return crud_call.bulk_create_shifts(db, rows, source="seed-demo")
    for row, reason, span in zip(rows, call_context.reasons(db, plan, time_off),
                                 call_context.reason_spans(db, plan)):
        row["reason"], (row["reason_from"], row["reason_to"]) = reason, span
    made = crud_call.create_run(db, rows, start=start, end=end)
    created = crud_call.bulk_create_shifts(db, rows, source="autofill", autofill_run_id=made.id)
    crud_call.snapshot_run(db, made, created)
    return created


def _free_that_day(people: list[Fellow], shift: CallShift, shifts: list[CallShift]) -> str:
    """Somebody without a shift on the date of this one."""
    busy = {other.fellow_id for other in shifts if other.date == shift.date}
    return next(person.id for person in people if person.id not in busy)


def _covers(db: Session, people: list[Fellow], past: list[CallShift]) -> None:
    """Two shifts to pay back, and one that is settled."""
    from crud import paybacks as crud_paybacks

    weeknights = [shift for shift in past if shift.date.weekday() < 4]
    for shift, settled in zip(weeknights[-9::3], (True, False, False)):
        row = crud_paybacks.record_cover(
            db, shift, _free_that_day(people, shift, past), payback_owed=True,
            reason="other", note=NOTES["cover"])
        if settled:
            crud_paybacks.settle(db, row, crud_paybacks.REPAID)


def _swaps(db: Session, people: list[Fellow], future: list[CallShift]) -> None:
    from crud import requests as crud_requests

    swap = next(shift for shift in future if shift.fellow_id == people[3].id)
    crud_requests.create_swap_request(
        db, shift_id=swap.id, from_fellow_id=swap.fellow_id,
        to_fellow_id=_free_that_day(people, swap, future), note=NOTES["swap"])
    give_away = next(shift for shift in future if shift.fellow_id == people[1].id)
    crud_requests.create_swap_request(
        db, shift_id=give_away.id, from_fellow_id=give_away.fellow_id, note=NOTES["give_away"])


# ── Library ───────────────────────────────────────────
def _seed_library(db: Session) -> list[str]:
    """Returns the ids of the articles. The first has a PDF and both summaries."""
    from crud import articles as crud_articles
    from crud import labels as crud_labels
    from services import ai_summaries
    from services.auto_labeler import AutoLabeler
    from services.specialty_sets import DEFAULT_SET

    storage.make_dirs()
    if db.query(Label).first() is None:
        crud_labels.apply_starter_set(db, DEFAULT_SET)
    labels = {label.name: label.id for label in crud_labels.list_labels(db)}
    ids = []
    for place, values in enumerate(ARTICLES):
        pdf_url = None
        if place == 0:
            name = f"{uuid.uuid4().hex}.pdf"
            (storage.library_dir() / name).write_bytes(
                text_pdf.write("\n\n".join([values["title"], *ARTICLE_TEXT])))
            pdf_url = f"/api/files/{name}"
        article = crud_articles.create_article(db, **values, pdf_url=pdf_url)
        for name in AutoLabeler().label_article(article.title, article.abstract, list(labels)):
            crud_labels.add_label_to_article(db, article.id, labels[name])
        crud_articles.regenerate_embeddings(db, article)
        ids.append(article.id)
        if place == 0:
            model, provider = SUMMARY_MODEL
            db.add_all(ArticleSummary(article_id=article.id, kind=kind, text=text, model=model,
                                      provider=provider, source=ai_summaries.source_of(article, kind))
                       for kind, text in SUMMARIES.items())
            db.commit()
    return ids


# ── Conferences ───────────────────────────────────────
def _seed_conferences(db: Session, people: list[Fellow], articles: list[str], today: date) -> None:
    """One conference of each kind of rhythm, with past and coming sessions."""
    from crud import conferences as crud
    from crud import fellows as crud_fellows
    from crud import settings as crud_settings

    words = crud_settings.trainee_words(db)

    def conference(template: str, offset: int, dates=(), **values):
        preset = {k: v for k, v in with_words(BY_KEY[template], words).items() if k != "key"}
        return crud.create_series(
            db, {**preset, "template": template, "start_date": today + timedelta(days=offset),
                 **values}, list(dates), today)[0]

    club = conference("journal_club", -26, start_time=time(12, 0), location=ROOMS[0])
    didactic = conference("didactic", -23, start_time=time(7, 30), location=ROOMS[1])
    rounds = conference("mm", -40, start_time=time(16, 0), location=ROOMS[1])
    research = conference(
        "research_meeting", 0, [today + timedelta(days=offset) for offset in (-8, 6, 34)],
        recurrence="none", start_date=None, start_time=time(13, 0), location=ROOMS[2])
    for series in (club, rounds):
        picks, _ = crud.suggest_presenters(
            db, series, today - timedelta(days=60), today + timedelta(days=90))
        crud.apply_presenters(db, series, [(pick.session_id, pick.person_id) for pick in picks])

    meetings = crud.list_sessions(db, series_id=club.id)
    for session, article_id in zip(meetings, articles):
        crud.update_session(db, session, {"article_ids": [article_id]})
    crud.update_session(db, next(row for row in meetings if row.date >= today),
                        {"note": NOTES["club"], "links": LINKS})
    faculty = [crud_fellows.get_fellow_by_name(db, name).id for name in DEMO_FACULTY]
    lectures = crud.list_sessions(db, end=today + timedelta(days=45), series_id=didactic.id)
    for place, session in enumerate(lectures):
        crud.update_session(db, session, {
            "title": LECTURES[place % len(LECTURES)], "links": LINKS[:1],
            "presenters": [{"fellow_id": faculty[place % len(faculty)]}]})
    crud.update_session(db, lectures[-2], {"status": "cancelled", "note": NOTES["cancelled"]})
    for session, title in zip(crud.list_sessions(db, series_id=rounds.id), CASE_REVIEWS * 2):
        crud.update_session(db, session, {"title": title})
    for place, session in enumerate(crud.list_sessions(db, series_id=research.id)):
        crud.update_session(db, session, {
            "title": NOTES["research"], "presenters": [{"fellow_id": people[place].id}]})
    for offset, kind in ((13, "deadline"), (9, "meeting")):
        crud.create_sessions(db, None, [today + timedelta(days=offset)], {"title": NOTES[kind]},
                             kind=kind)


# ── Projects, announcements, documents ────────────────
def _seed_projects(db: Session, people: list[Fellow], today: date) -> None:
    from crud import projects as crud_projects

    for project in PROJECTS:
        values = {k: v for k, v in project.items() if k not in ("due", "who", "tasks")}
        crud_projects.create_project(
            db, **values,
            target_date=None if project["due"] is None else today + timedelta(days=project["due"]),
            fellow_ids=[people[place].id for place in project["who"]],
            tasks=[{"title": title, "status": status, "due_date": today + timedelta(days=due)}
                   for title, status, due in project["tasks"]])


def _seed_notices(db: Session, today: date) -> None:
    from crud import hub as crud_hub

    for title, body, pinned, days in ANNOUNCEMENTS:
        crud_hub.create_announcement(
            db, title=title, body=body, pinned=pinned,
            expires_on=None if days is None else today + timedelta(days=days))
    for title, url, category in RESOURCES:
        crud_hub.create_resource(db, title=title, url=url, category=category)


def _seed_documents(db: Session) -> int:
    from crud import documents as crud_documents
    from services.document_check import CLEAR, Check

    storage.make_dirs()
    ids, count = {None: None}, 0
    for name, parent, files in FOLDERS:
        ids[name] = crud_documents.create_folder(db, name, ids[parent]).id
        for file_name, content in files.items():
            is_pdf = isinstance(content, list)
            data = text_pdf.write("\n\n".join(content)) if is_pdf else content.encode()
            part = storage.documents_dir() / f"{uuid.uuid4().hex}.part"
            part.write_bytes(data)
            crud_documents.add_file(db, part, name=file_name, folder_id=ids[name], size=len(data),
                                    is_pdf=is_pdf, check=Check(CLEAR))
            count += 1
    return count
