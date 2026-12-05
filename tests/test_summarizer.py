"""Regression tests for the fallback used when Groq's output is invalid."""

from datetime import datetime, timezone
from pathlib import Path
import sys

import pytest

import main
from src import collector, mailer, ranker, renderer, summarizer
from src.validator import ConfidenceLevel


TITLE = "Researchers publish a reproducible evaluation of language models"
DESCRIPTION = "The study compares model results using a published evaluation dataset."


def make_article(description):
    return collector.RawArticle(
        title=TITLE,
        url="https://example.com/model-evaluation",
        source_name="Test Feed",
        category="research",
        published_at=datetime.now(timezone.utc),
        description=description,
    )


@pytest.mark.parametrize("description", ["", " " * 60, "Too short.", TITLE.swapcase()])
def test_fallback_handles_missing_or_unusable_descriptions(description):
    article = make_article(description)
    story = summarizer._make_fallback_story(article, 1)

    assert "not provide enough detail" in story.summary
    assert story.original_url == article.url
    assert story.confidence is ConfidenceLevel.LOW


@pytest.mark.parametrize("description", [DESCRIPTION, " " + DESCRIPTION + " ", "A" * 500])
def test_fallback_preserves_usable_descriptions(description):
    story = summarizer._make_fallback_story(make_article(description), 1)

    assert story.summary == description.strip()[:400]


def test_invalid_groq_json_still_renders_dry_run_without_sending(monkeypatch, tmp_path):
    article = make_article("")
    template_dir = Path(__file__).resolve().parents[1] / "templates"
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(sys, "argv", ["main.py", "--dry-run"])
    monkeypatch.setattr(collector, "collect_articles", lambda **kwargs: [article])
    monkeypatch.setattr(ranker, "rank_articles", lambda articles: articles)
    monkeypatch.setattr(summarizer, "_get_client_and_model", lambda: (object(), "test-model"))
    monkeypatch.setattr(summarizer, "_call_with_retry", lambda **kwargs: '{"stories": [oops]}')

    render = renderer.render_email
    monkeypatch.setattr(renderer, "render_email", lambda edition: render(edition, template_dir=str(template_dir)))

    def unexpected_send(**kwargs):
        pytest.fail("Preview mode must not send email")

    monkeypatch.setattr(mailer, "send_email", unexpected_send)

    assert main.main() == 0
    [preview] = list((tmp_path / "data").glob("preview_*.html"))
    html = preview.read_text(encoding="utf-8")
    assert article.url in html
    assert "not provide enough detail" in html
    assert not (tmp_path / "data" / "sent_stories.json").exists()
