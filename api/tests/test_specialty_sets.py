"""The starter label sets: complete, clean, listed before login, and in the image."""

import fnmatch
import pathlib
import re

import pytest

from helpers import CHIEF_PASSWORD, CSRF, FELLOW_PASSWORD
from models import AuthCredential, Label
from services import phi_guard, specialty_sets

ROOT = pathlib.Path(__file__).resolve().parents[2]

COMMON = {"Guidelines", "Landmark Study", "Clinical Trial / RCT",
          "Meta-Analysis / Systematic Review", "Basic Science", "Quality Improvement",
          "Recommended", "Required"}
# What installs from before the specialty list already have.
OLD_GI = {
    "IBD - Crohn's Disease", "IBD - Ulcerative Colitis", "Hepatology", "Interventional Endoscopy",
    "Endoscopic Ultrasound (EUS)", "Therapeutic Endoscopy", "Pancreatology", "Motility",
    "GI Oncology", "Nutrition / Metabolism", "GERD / Esophageal", "Small Bowel", "Colon / Rectal",
    "General GI"}
OLD_IM = {
    "General Medicine", "Cardiology", "Pulmonology / Critical Care", "Endocrinology / Diabetes",
    "Nephrology / Hypertension", "Infectious Disease", "Rheumatology", "Hematology / Oncology",
    "Geriatrics", "Preventive Medicine"}

NAMES = list(dict.fromkeys(name for names in specialty_sets.headings().values() for name in names))
TOPICS = specialty_sets.specialty_topics()


def test_every_acgme_name_has_a_set_and_nothing_else_does():
    assert len(NAMES) == 145
    assert set(TOPICS) == set(NAMES)
    assert set(specialty_sets.starter_sets()) == set(NAMES) | {"none"}
    assert specialty_sets.starter_sets()["none"] == []
    assert specialty_sets.DEFAULT_SET == "Internal Medicine"


def test_the_common_labels_come_with_every_set():
    assert set(specialty_sets.common_labels()) == COMMON
    for name in NAMES:
        assert COMMON <= set(specialty_sets.starter_sets()[name]), name


def test_labels_from_before_are_kept():
    assert set(TOPICS["Gastroenterology"]) == OLD_GI
    assert set(TOPICS["Internal Medicine"]) == OLD_IM


@pytest.mark.parametrize("name", NAMES)
def test_a_set_is_usable(name):
    topics = TOPICS[name]
    # Gastroenterology had 14 before there was a limit.
    assert 8 <= len(topics) <= (14 if name == "Gastroenterology" else 12)
    labels = specialty_sets.starter_sets()[name]
    assert len({label.lower() for label in labels}) == len(labels)
    for label, words in {**topics, **specialty_sets.common_labels()}.items():
        assert label == label.strip() and len(label) <= 60, label
        assert re.fullmatch(r"[\w /&,()'-]+", label), label  # no leftovers such as ***
        assert phi_guard.find_violation(label, phi_guard.STRICT) is None, label
        assert 3 <= len(words) <= 6, label
        assert len(set(words)) == len(words), label
        for word in words:
            assert word == word.lower().strip() and len(word) >= 3 and "*" not in word, word


def test_a_label_is_spelled_one_way_in_all_sets():
    spellings = {}
    for labels in specialty_sets.starter_sets().values():
        for label in labels:
            assert spellings.setdefault(label.lower(), label) == label


def test_no_keyword_is_a_word_of_every_abstract():
    generic = {"study", "patient", "patients", "treatment", "outcome", "outcomes", "risk", "management",
               "evaluation", "therapy", "care", "clinical", "trial", "quality", "function", "support",
               "repair", "recovery", "surgical outcome", "monitoring", "disease", "mortality"}
    for name, topics in TOPICS.items():
        for label, words in topics.items():
            assert not generic & set(words), (name, label)


# ── The list on the setup page ────────────────────────
@pytest.mark.parametrize("who", ["anon_client", "fellow_client", "client"])
def test_the_list_needs_no_login_and_says_nothing_about_the_install(request, who):
    caller = request.getfixturevalue(who)
    first = caller.get("/api/labels/starter-sets")
    assert first.status_code == 200
    assert set(first.json()) == {"default", "groups"}
    assert first.json()["default"] == "Internal Medicine"
    groups = {group["heading"]: group["specialties"] for group in first.json()["groups"]}
    assert groups == specialty_sets.headings()
    # A subspecialty stands wherever ACGME lists it.
    assert "Sleep Medicine" in groups["Internal Medicine"]
    assert "Sleep Medicine" in groups["Psychiatry"]
    # Labels of this install make no difference to the answer.
    request.getfixturevalue("client").post("/api/labels", json={"name": "Our own label"})
    assert caller.get("/api/labels/starter-sets").json() == first.json()


@pytest.mark.parametrize("name", NAMES)
def test_every_set_can_be_added(client, name):
    wanted = specialty_sets.starter_sets()[name]
    assert client.post("/api/labels/starter-set", json={"set_name": name}).json() == {
        "added": wanted, "skipped": []}
    assert {label["name"] for label in client.get("/api/labels").json()["labels"]} == set(wanted)


@pytest.mark.parametrize("name", [
    "internal medicine", "Internal Medicine ", "gastroenterology", "general medicine", "None", "",
    "x" * 101, None, 3])
def test_a_name_that_is_not_on_the_list_is_refused(client, db_session, name):
    assert client.post("/api/labels/starter-set", json={"set_name": name}).status_code == 422
    db_session.query(AuthCredential).delete()
    db_session.commit()
    body = {"chief_password": CHIEF_PASSWORD, "fellow_password": FELLOW_PASSWORD,
            "time_zone": "America/Chicago", "starter_set": name}
    assert client.post("/api/auth/setup", json=body, headers=CSRF).status_code == 422
    assert db_session.query(AuthCredential).count() == 0
    assert db_session.query(Label).count() == 0


# ── The image ─────────────────────────────────────────
def test_the_data_files_reach_the_image():
    """The Dockerfile copies api/; .dockerignore must not hold the files back."""
    assert re.search(r"^COPY api/ \./$", (ROOT / "Dockerfile").read_text(), re.M)
    files = sorted(specialty_sets.DATA_DIR.glob("*.json"))
    assert len(files) > 2
    rules = [line for line in (ROOT / ".dockerignore").read_text().splitlines()
             if line and not line.startswith("#")]
    for file in files:
        parts = file.relative_to(ROOT).parts
        paths = ["/".join(parts[:count]) for count in range(1, len(parts) + 1)]
        ignored = False
        for rule in rules:
            pattern = rule.lstrip("!").removeprefix("**/")
            hit = any(len(path.split("/")) == len(pattern.split("/")) and fnmatch.fnmatch(path, pattern)
                      or rule.lstrip("!").startswith("**/") and fnmatch.fnmatch(path.split("/")[-1], pattern)
                      for path in paths)
            if hit:
                ignored = not rule.startswith("!")
        assert not ignored, file.name
