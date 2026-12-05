"""
src/renderer.py — Phase 5: Jinja2 HTML Email Renderer

Takes a validated BriefEdition and renders it to a responsive HTML email
using the Jinja2 template in templates/email.html.j2.

Design:
- The template is the single source of visual truth.
- The renderer only passes data; it never applies business logic.
- Output is a complete HTML string ready for the mailer.
"""

from __future__ import annotations

import logging
import os

from jinja2 import Environment, FileSystemLoader, select_autoescape

from src.validator import BriefEdition, StoryCategory

logger = logging.getLogger(__name__)

# ─── Category Labels ──────────────────────────────────────────────────────────

CATEGORY_LABELS: dict[str, str] = {
    StoryCategory.LLM_RELEASES.value: "🧠 LLM & Foundation Models",
    StoryCategory.AGENTS.value:       "🤖 Agents & Automation",
    StoryCategory.RAG.value:          "🔍 RAG, Embeddings & Vector DBs",
    StoryCategory.RESEARCH.value:     "📄 Research & Papers",
    StoryCategory.OPEN_SOURCE.value:  "🛠️ Open-Source & Developer Tools",
    StoryCategory.MLOPS.value:        "⚙️ MLOps & Infrastructure",
    StoryCategory.INDUSTRY.value:     "🏢 Industry & Funding",
    StoryCategory.SAFETY.value:       "🛡️ AI Safety & Policy",
    StoryCategory.GENERAL_AI.value:   "🌐 General AI",
}

_DESKS = {
    "models": ("02", "Model Watch"),
    "market": ("03", "Companies & People"),
    "engineering": ("04", "Engineering Desk"),
}
_ASSET_ROOT = "https://raw.githubusercontent.com/anubhav7723/AI-News-Brief/main/assets"


def story_desk(story) -> str:
    if story.desk:
        return story.desk
    return {
        StoryCategory.LLM_RELEASES: "models",
        StoryCategory.INDUSTRY: "market",
    }.get(story.category, "engineering")


def render_email(edition: BriefEdition, template_dir: str | None = None) -> str:
    """Render the full newspaper as one responsive, attachment-free email."""
    env = Environment(
        loader=FileSystemLoader(template_dir or os.environ.get("TEMPLATE_DIR", "templates")),
        autoescape=select_autoescape(["html", "j2"]),
    )
    template = env.get_template("email.html.j2")
    ordered = sorted(edition.stories, key=lambda story: story.rank)
    lead, *remaining = ordered
    sections = []
    for desk, (number, title) in _DESKS.items():
        stories = [story for story in remaining if story_desk(story) == desk]
        if stories:
            sections.append({"number": number, "title": title, "stories": stories})
    asset_root = os.getenv("NEWS_ASSET_BASE_URL", _ASSET_ROOT).rstrip("/")
    if not asset_root.startswith("https://"):
        asset_root = _ASSET_ROOT
    art = story_desk(lead)
    html = template.render(
        edition_date=edition.edition_date, total_stories=len(ordered),
        lead=lead, lead_desk=_DESKS[art][1], sections=sections,
        hero_url=f"{asset_root}/cover-{art}.png",
        hero_alt={
            "models": "Editorial illustration of a processor and interconnected model layers",
            "market": "Editorial illustration of connected companies and a market data skyline",
            "engineering": "Editorial illustration of a branching engineering blueprint",
        }[art],
        learn_today=edition.learn_today,
    )
    logger.info("Rendered HTML email (%d bytes) for edition '%s'",
                len(html.encode("utf-8")), edition.edition_date)
    return html
