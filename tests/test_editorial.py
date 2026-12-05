from datetime import datetime, timedelta, timezone
from email import message_from_string
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

from bs4 import BeautifulSoup

from src import collector, history, ranker, renderer, summarizer
from src.cleaner import clean_and_deduplicate
from src.collector import RawArticle
from src.editorial import classify, relevant
from src.mailer import _build_message
from src.sources import parse_page


def item(title="Introducing Gemini 4 Neon", url="https://blog.google/innovation-and-ai/models-and-research/gemini-models/introducing-gemini-4-neon/",
         publisher="Google", category="industry", description="Gemini 4 Neon is rolling out in the Gemini API and Google AI Studio."):
    return RawArticle(title, url, publisher or "Independent outlet", category,
                      datetime.now(timezone.utc), description, 1 if publisher else 3, publisher)


def test_neon_is_primary_rollout_and_breaks_through_candidate_cap(monkeypatch):
    neon = item()
    crowd = [item(f"AI research item number {i}", f"https://example.com/{i}", None, "research")
             for i in range(35)]
    market = item("Sundar Pichai discusses Google's AI infrastructure", "https://blog.google/company-news", description="")
    monkeypatch.setattr(ranker, "_get_client_and_model", lambda: (object(), "mock"))
    monkeypatch.setattr(ranker, "_call_with_retry", lambda **kwargs: '{"selected":[oops]}')
    ranked = ranker.rank_articles(crowd + [neon, market], n_select=5)
    assert classify(neon)[:3] == ("models", "Rolling out", "model:gemini-4-neon:rolling out")
    assert ranked[:2] == [neon, market]
    assert len(ranked) == len({article.url for article in ranked}) == 5


def test_future_and_unverified_reports_are_not_released():
    future = item("Introducing Gemini 4 Neon, coming soon")
    report = item("Gemini 4 Neon reportedly launches next month", publisher=None)
    assert classify(future)[1] == "Announced"
    assert classify(report)[1] is None
    assert not relevant(report)


def test_release_is_deduplicated_across_google_urls_and_send_history():
    a = item()
    twin = item("Google rolls out Gemini 4 Neon", "https://deepmind.google/blog/neon")
    new_phase = item("Gemini 4 Neon is generally available", "https://deepmind.google/blog/neon-ga")
    cleaned = clean_and_deduplicate([a, twin, new_phase], frozenset(), [])
    assert cleaned == [a, new_phase]
    sent = history.add_sent_stories([], [summarizer._make_fallback_story(a, 1)], "18 November 2026")
    assert clean_and_deduplicate([twin, new_phase], history.get_sent_urls(sent), history.get_sent_titles(sent),
                                 sent_events=history.get_sent_events(sent)) == [new_phase]
    assert history.latest_sent_at(sent) is not None


def test_official_changelog_parses_multiple_entries_without_conflating_urls():
    doc = """<main><h3 id="december-4-2026">December 4, 2026</h3>
    <!--comment--><ul><li>Claude Opus 5.5 is now available for API users today.</li>
    <li>New usage analytics are now available for all customer accounts.</li></ul><h3>More</h3></main>"""
    rows = parse_page(doc, "https://platform.claude.com/docs/en/release-notes/overview", "dated_changelog")
    assert len(rows) == 2 and rows[0][2].day == 4
    assert rows[0][1] != rows[1][1] and rows[0][4] != rows[1][4]


def test_openai_and_newsroom_parse_approved_source_structures():
    note = """<main><div><h3>December, 2026</h3><div><div>
    <div><div data-variant="outline">Dec 3</div></div><div><div class="xxChangelogMarkdownxx">
    <p>GPT-6.2 is now available for API use.</p></div></div></div></div></div></main>"""
    rows = parse_page(note, "https://developers.openai.com/api/docs/changelog", "openai_changelog")
    assert len(rows) == 1 and rows[0][2].day == 3
    news = """<main><article><time>Nov 18, 2026</time><a href="/news/models">
    <h3>Introducing Claude Fable 5.2</h3><p>The new model is now available.</p></a></article></main>"""
    rows = parse_page(news, "https://www.anthropic.com/news", "newsroom")
    assert rows[0][:2] == ("Introducing Claude Fable 5.2", "https://www.anthropic.com/news/models")
    assert rows[0][3] == "The new model is now available."


def test_official_lookback_catches_up_without_widening_secondary(monkeypatch):
    checked = {}
    def fetch(feed_cfg, max_age_hours, **kwargs):
        checked[feed_cfg["name"]] = max_age_hours
        return []
    monkeypatch.setattr(collector, "_fetch_feed", fetch)
    monkeypatch.setattr(collector.time, "sleep", lambda _: None)
    collector.collect_articles(last_sent_at=datetime.now(timezone.utc) - timedelta(days=20))
    assert checked["Google DeepMind"] == 168
    assert checked["The Verge"] == 36


def test_non_official_link_cannot_inherit_a_publisher(monkeypatch):
    now = datetime.now(timezone.utc)
    xml = f"""<rss version="2.0"><channel><title>Example</title><description>test</description>
    <link>https://blog.google</link><item><title>Introducing Gemini 4 Neon</title>
    <link>https://unrelated.example/launch</link><pubDate>{now.strftime('%a, %d %b %Y %H:%M:%S GMT')}</pubDate>
    <description>&lt;b&gt;Early release announcement&lt;/b&gt;</description></item></channel></rss>"""
    response = Mock(content=xml.encode(), url="https://blog.google/rss")
    monkeypatch.setattr(collector.requests, "get", lambda *args, **kwargs: response)
    [article] = collector._fetch_feed({"url":response.url,"name":"Google","publisher":"Google"},36,30,15,"test")
    assert article.publisher is None
    assert article.description == "Early release announcement"


def test_every_story_is_in_email_and_mime_has_no_attachment(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    neon = item()
    market = item("OpenAI publishes a statement featuring Sam Altman", "https://openai.com/news/example", "OpenAI",
                  description="The company announced an update to how developers can access its platform.")
    another_model = item("Claude Opus 5.5 is now available", "https://www.anthropic.com/news/opus", "Anthropic")
    edition = summarizer.summarise_stories([neon, another_model, market], "18 November 2026")
    rendered = renderer.render_email(edition)
    soup = BeautifulSoup(rendered, "html.parser")
    for article in (neon, another_model, market):
        assert soup.select_one(f'a[href="{article.url}"]')
    assert soup.img["src"].endswith("/cover-models.png")
    assert soup.img["alt"]
    assert "Rolling out" in soup.get_text() and "Model Watch" in soup.get_text()
    assert "Companies & People" in soup.get_text() and "Sam Altman" in soup.get_text()
    assert len(rendered.encode()) < 95_000
    mime = message_from_string(_build_message("sender@example.com", "reader@example.com", edition.edition_date, rendered).as_string())
    assert {part.get_content_type() for part in mime.walk()} == {"multipart/alternative", "text/plain", "text/html"}
    assert not any(part.get_content_disposition() == "attachment" for part in mime.walk())
    for desk in ("models", "market", "engineering"):
        assert (Path("assets") / f"cover-{desk}.png").read_bytes().startswith(b"\x89PNG")


def test_gemini_markdown_changelog_lists_neon_on_the_exact_release_date():
    release_notes = b'''# Release notes

## November 18, 2026  {% id="11-18-2026" %}

*   **Gemini 4 Neon (`gemini-4-neon`) generally available (GA)**: Released
    [Gemini 4 Neon](/docs/models/gemini-4-neon) in the Gemini API.

## November 13, 2026  {% id="11-13-2026" %}

*   Another published change applies to the SDK.
'''
    rows = parse_page(release_notes, "https://aistudio.google.com/docs/changelog.md", "markdown_changelog")
    title, url, date, description, _ = rows[0]
    assert len(rows) == 2
    assert date.date().isoformat() == "2026-11-18"
    assert url.startswith("https://aistudio.google.com/docs/changelog#11-18-2026")
    assert classify(item(title, url, category="llm_releases", description=description))[1] == "Released"
