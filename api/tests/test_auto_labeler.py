"""Tests for the AI auto-labeler service."""
import pytest
from services.auto_labeler import AutoLabeler


@pytest.fixture
def labeler():
    return AutoLabeler()


def test_keyword_match_crohns(labeler):
    matched = labeler._keyword_match(
        "Crohn's disease treatment",
        "A study evaluating anti-TNF therapy in Crohn's patients",
        ["IBD - Crohn's Disease", "GI Oncology", "Hepatology"]
    )
    assert "IBD - Crohn's Disease" in matched


def test_keyword_match_pancreatic(labeler):
    matched = labeler._keyword_match(
        "Acute pancreatitis management",
        "Randomized trial of early vs delayed intervention in pancreatic inflammation",
        ["Pancreatology", "Clinical Trial / RCT", "Hepatology"]
    )
    assert "Pancreatology" in matched
    assert "Clinical Trial / RCT" in matched
    assert "Hepatology" not in matched


def test_keyword_match_no_match(labeler):
    matched = labeler._keyword_match(
        "Exercise physiology",
        "Cardiovascular benefits of endurance training",
        ["Pancreatology", "GI Oncology"]
    )
    assert matched == []


def test_keyword_match_meta_analysis(labeler):
    matched = labeler._keyword_match(
        "Meta-analysis of screening strategies",
        "We conducted a systematic review and meta-analysis of colon cancer screening",
        ["Meta-Analysis / Systematic Review", "Colon / Rectal"]
    )
    assert "Meta-Analysis / Systematic Review" in matched
    assert "Colon / Rectal" in matched


def test_keyword_match_guidelines(labeler):
    matched = labeler._keyword_match(
        "Clinical practice guidelines for IBD",
        "Consensus statement and guideline recommendations",
        ["Guidelines", "IBD - Crohn's Disease"]
    )
    assert "Guidelines" in matched


def test_keyword_match_gerd(labeler):
    matched = labeler._keyword_match(
        "GERD and Barrett's esophagus",
        "Reflux disease progression to esophageal adenocarcinoma",
        ["GERD / Esophageal", "GI Oncology"]
    )
    assert "GERD / Esophageal" in matched


def test_label_article_with_db(client, db_session):
    """Test the full auto-label flow with a real database."""
    from crud import articles as crud_articles, labels as crud_labels
    from services.auto_labeler import auto_label_article
    
    # Seed the starter labels first
    crud_labels.apply_starter_set(db_session, "Gastroenterology")
    
    article = crud_articles.create_article(
        db_session,
        title="Crohn's Disease: A Randomized Trial of Anti-TNF Therapy",
        abstract="We conducted a randomized double-blind placebo-controlled trial evaluating anti-TNF therapy in patients with Crohn's disease.",
        status="in_pool",
    )
    
    # Without API key, should fall back to keyword matching
    matched = auto_label_article(db_session, article)
    
    assert "IBD - Crohn's Disease" in matched
    assert "Clinical Trial / RCT" in matched


@pytest.mark.parametrize("title,wanted,unwanted", [
    # Each once matched in the middle of a word: infa-rct-ion, oth-er st-udies.
    ("Anterior myocardial infarction", "Coronary Artery Disease", "Clinical Trial / RCT"),
    ("Tenecteplase in acute stroke", "Thrombolysis", "Amyotrophic Lateral Sclerosis"),
    ("Goals also reached by ALS patients", "Amyotrophic Lateral Sclerosis", "Thrombolysis"),
    ("Two RCTs of ERCP timing", "Clinical Trial / RCT", "Hepatology"),
])
def test_keywords_match_whole_words(labeler, title, wanted, unwanted):
    matched = labeler._keyword_match(title, "", [wanted, unwanted, "A label of our own"])
    assert matched == [wanted]


@pytest.mark.parametrize("specialty,title,label", [
    ("Pediatric Surgery", "Fetoscopic endoluminal tracheal occlusion for severe left diaphragmatic hernia",
     "Congenital Diaphragmatic Hernia"),
    ("Nephrology", "Dapagliflozin and albuminuria in patients with chronic kidney disease",
     "Chronic Kidney Disease"),
    ("Ophthalmology", "Aflibercept or bevacizumab for diabetic macular edema",
     "Diabetic Retinopathy and Macular Edema"),
    ("Forensic Psychiatry", "Predictors of competency restoration after hospitalization",
     "Competence to Stand Trial"),
    ("Orthopaedic Trauma", "Hemiarthroplasty or total hip arthroplasty for femoral neck fracture",
     "Hip Fractures"),
    ("Medical Toxicology", "Intravenous acetylcysteine regimens for paracetamol overdose",
     "Acetaminophen Poisoning"),
    ("Radiation Oncology", "Hypofractionated whole-breast irradiation", "Breast Cancer"),
    ("Maternal-Fetal Medicine", "Vaginal progesterone for a short cervical length in twin gestation",
     "Preterm Birth Prevention"),
])
def test_an_article_of_the_specialty_gets_its_label(labeler, specialty, title, label):
    from services.specialty_sets import starter_sets

    matched = labeler._keyword_match(title, "", starter_sets()[specialty])
    assert label in matched
    assert len(matched) <= 4  # keywords that fit every article would be useless
