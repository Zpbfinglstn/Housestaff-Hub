"""Starting points for a new conference. The chief may change every value.

``template`` stays on the series only as a hint for icons and wording. Moving
sessions and choosing presenters is for the chief everywhere, until the chief
opens it for a series (``trainees_can_schedule``).
"""

_DEFAULTS = {
    "recurrence": "weekly", "interval_weeks": 1, "presenters_per_session": 1,
    "trainees_can_edit": True, "trainees_can_schedule": False, "articles_enabled": False,
}


def _template(key, name, color, description, **values):
    return {"key": key, "name": name, "color": color, "description": description,
            **_DEFAULTS, **values}


TEMPLATES = [
    _template("journal_club", "Journal Club", "#2563EB",
              "One {trainee} presents an article from the library.",
              interval_weeks=2, articles_enabled=True),
    _template("mm", "Morbidity and Mortality", "#DC2626",
              "Case review. Link to slides in approved storage; never enter patient details.",
              recurrence="monthly"),
    _template("didactic", "Didactics", "#0891B2", "Teaching sessions and lectures.",
              trainees_can_edit=False),
    _template("radiology", "Radiology Conference", "#7C3AED", "Imaging review with radiology."),
    _template("pathology", "Pathology Conference", "#DB2777", "Slide review with pathology."),
    _template("grand_rounds", "Grand Rounds", "#B45309", "A longer talk for the whole department.",
              trainees_can_edit=False),
    _template("board_review", "Board Review", "#059669", "Questions and topics for the boards.",
              presenters_per_session=0, trainees_can_edit=False),
    _template("research_meeting", "Research Meeting", "#4F46E5", "Progress on research projects."),
    _template("blank", "New conference", "#475569", "Start from nothing.",
              recurrence="none", trainees_can_edit=False),
]
BY_KEY = {template["key"]: template for template in TEMPLATES}


def with_words(template: dict, words: dict[str, str]) -> dict:
    """The template as the user sees and stores it: the program's word for its
    trainees in place of the placeholder in the description."""
    return {**template,
            "description": template["description"].format(trainee=words["one"])}
