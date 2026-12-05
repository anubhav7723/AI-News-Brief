"""Deterministic editorial metadata for coverage and deduplication."""

import re

_MODEL = re.compile(
    r"\b(?:gemini[ -]\d+(?:\.\d+)?(?:[ -](?:neon|carbon|hydrogen|argon|flash|pro|ultra|audio|omni|live)(?:[ -](?:lite|translate))?)?"
    r"|gpt[ -]\d+(?:\.\d+)?(?:[ -](?:mini|nano|pro|cyber|codex|instant|thinking))?"
    r"|claude[ -](?:opus|sonnet|haiku|fable|mythos)[ -]\d+(?:\.\d+)?"
    r"|grok[ -]\d+(?:\.\d+)?(?:[ -](?:fast|mini|heavy))?)\b",
    re.I,
)
_RELEASE = re.compile(r"\b(?:releas(?:e[ds]?|ing)|launch(?:ed|es|ing)?|now available|generally available|debuts?|ships?)\b", re.I)
_ROLLOUT = re.compile(r"\b(?:roll(?:s|ed|ing)? out|rollout)\b", re.I)
_PREVIEW = re.compile(r"\b(?:public preview|private preview|early access|beta|research preview)\b", re.I)
_ANNOUNCED = re.compile(r"\b(?:introduc\w+|announc\w+|upcoming|coming soon|next frontier)\b", re.I)
_FUTURE = re.compile(r"\b(?:will (?:be (?:generally )?available|release|launch|roll out)|coming soon|not yet available|planned release|launch delayed|release delayed|upcoming|next frontier)\b", re.I)
_NON_RELEASE = re.compile(r"\b(?:retir\w+|deprecat\w+|shut(?:ting)? down|remov\w+|discontinu\w+|cancel\w+)\b", re.I)
_RUMOR = re.compile(r"\b(?:rumou?rs?|leak(?:ed|s)?|reportedly)\b", re.I)
_AI = re.compile(r"\b(?:ai|llms?|large language models?|machine learning|artificial intelligence|"
                 r"openai|anthropic|chatgpt|claude|deepmind|gemini|grok|xai)\b", re.I)

_LEADERS = ("Sam Altman", "Dario Amodei", "Daniela Amodei", "Sundar Pichai",
            "Demis Hassabis", "Elon Musk", "Jensen Huang", "Mark Zuckerberg")


def classify(article):
    """Return desk, source-supported status, model-event key, and named leaders."""
    headline = article.title
    content = f"{headline}. {article.description}"
    leaders = tuple(person for person in _LEADERS if re.search(r"\b" + re.escape(person) + r"\b", content, re.I))
    models = tuple(dict.fromkeys(re.sub(r"[ -]+", "-", m.lower()) for m in _MODEL.findall(headline)))
    status = None
    if article.publisher and models and not _NON_RELEASE.search(headline):
        # The headline beats incidental mentions in the description. A presale/
        # upcoming item isn't a launch just because it uses the word "release".
        if _FUTURE.search(headline):
            status = "Announced"
        elif _ROLLOUT.search(headline):
            status = "Rolling out"
        elif _PREVIEW.search(headline):
            status = "Preview"
        elif _RELEASE.search(headline):
            status = "Released"
        elif _ANNOUNCED.search(headline):
            evidence = article.description[:400]
            if _FUTURE.search(evidence):
                status = "Announced"
            elif _ROLLOUT.search(evidence):
                status = "Rolling out"
            elif _PREVIEW.search(evidence):
                status = "Preview"
            elif _RELEASE.search(evidence):
                status = "Released"
            else:
                status = "Announced"
    desk = (
        "models" if status or article.category == "llm_releases" else
        "market" if article.category == "industry" or leaders else "engineering"
    )
    event = "model:" + "+".join(sorted(models)) + ":" + status.lower() if status else None
    return desk, status, event, leaders


def relevant(article):
    if article.publisher:
        return True
    if article.category == "industry":
        return bool(_AI.search(article.title)) and not _RUMOR.search(article.title)
    return True
