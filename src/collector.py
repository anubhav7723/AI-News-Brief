"""
src/collector.py — Phase 2: RSS/Atom Feed Collector

Fetches articles from curated feeds defined in config/feeds.yaml.
Returns a list of RawArticle objects filtered to the configured time window.

Design principles:
- Each feed is fetched independently; a failure in one does not abort others.
- Publication dates are parsed strictly; articles with no parseable date are
  given a sentinel value of None and later filtered out by the cleaner.
- No article content is executed or trusted as instructions.
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from typing import Optional
from urllib.parse import urlparse, urlsplit

import feedparser
import requests
import yaml
from bs4 import BeautifulSoup

from src.editorial import relevant
from src.sources import parse_page

logger = logging.getLogger(__name__)

# ─── Data Model ───────────────────────────────────────────────────────────────

@dataclass
class RawArticle:
    """Immutable record produced by the collector."""
    title: str
    url: str
    source_name: str
    category: str
    published_at: Optional[datetime]   # None if not parseable
    description: str = ""
    priority: int = 3                  # 1=high, 3=low (from feed config)
    publisher: str | None = None       # Set only for first-party links
    source_key: str | None = None      # Distinguishes entries that share a changelog URL


# ─── Config Loader ────────────────────────────────────────────────────────────

def load_feed_config(path: str | None = None) -> dict:
    """Load and return the feeds YAML configuration."""
    config_path = path or os.getenv("FEEDS_CONFIG_PATH", "config/feeds.yaml")
    with open(config_path, "r", encoding="utf-8") as fh:
        config = yaml.safe_load(fh)
    logger.debug("Loaded feed config from %s (%d feeds)", config_path, len(config.get("feeds", [])))
    return config


# ─── Date Parsing ─────────────────────────────────────────────────────────────

def _parse_date(entry: feedparser.FeedParserDict) -> Optional[datetime]:
    """
    Try to extract a timezone-aware UTC datetime from a feedparser entry.
    Returns None if no valid date can be determined — never assumes 'now'.
    """
    for attr in ("published_parsed", "updated_parsed", "created_parsed"):
        t = getattr(entry, attr, None)
        if t is not None:
            try:
                dt = datetime(*t[:6], tzinfo=timezone.utc)
                # Sanity check: reject dates in the far future or before 2020
                now = datetime.now(timezone.utc)
                if datetime(2020, 1, 1, tzinfo=timezone.utc) <= dt <= now + timedelta(hours=2):
                    return dt
            except (ValueError, TypeError, OverflowError):
                continue
    return None


# ─── URL Validation ───────────────────────────────────────────────────────────

def _is_valid_url(url: str) -> bool:
    """Return True if *url* looks like a syntactically valid http/https URL."""
    try:
        parsed = urlparse(url)
        return parsed.scheme in ("http", "https") and bool(parsed.netloc)
    except Exception:
        return False


# ─── Feed Fetcher ─────────────────────────────────────────────────────────────

def _feed_text(value: str) -> str:
    if "<" not in value and "&" not in value:
        return value.strip()
    return BeautifulSoup(value, "html.parser").get_text(" ", strip=True)


def _fetch_feed(
    feed_cfg: dict,
    max_age_hours: int,
    max_per_feed: int,
    timeout: int,
    user_agent: str,
) -> list[RawArticle]:
    """
    Fetch a single RSS/Atom feed and return a list of RawArticle objects.
    Exceptions are caught here so one bad feed doesn't kill the pipeline.
    """
    url: str = feed_cfg["url"]
    name: str = feed_cfg["name"]
    category: str = feed_cfg.get("category", "general_ai")
    priority: int = feed_cfg.get("priority", 3)

    cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)

    try:
        source_format = feed_cfg.get("format", "rss")
        accept = {
            "rss": "application/rss+xml, application/atom+xml, */*",
            "markdown_changelog": "text/markdown, text/plain",
        }.get(source_format, "text/html")
        response = requests.get(url, headers={"User-Agent": user_agent, "Accept": accept}, timeout=timeout)
        response.raise_for_status()
        if source_format == "rss":
            parsed = feedparser.parse(response.content, response_headers={"content-location": response.url})
            entries = []
            for entry in parsed.entries:
                title = _feed_text(entry.get("title") or "")
                link = (entry.get("link") or entry.get("url") or "").strip()
                value = entry.get("summary") or entry.get("description") or next(
                    (data.get("value", "") for data in entry.get("content", []) if data.get("value")), ""
                )
                description = _feed_text(value)
                entries.append((title, link, _parse_date(entry), description, None))
        else:
            entries = parse_page(response.content, response.url, source_format)
        if not entries:
            logger.warning("Source %s: no usable entries (%s); check the feed or markup", name, url)
            return []

        articles = []
        for title, link, published_at, description, source_key in sorted(
            entries, key=lambda item: item[2] or datetime.min.replace(tzinfo=timezone.utc), reverse=True
        )[:max_per_feed]:
            if len(title) < 10 or not _is_valid_url(link) or not published_at:
                continue
            if published_at < cutoff or published_at > datetime.now(timezone.utc) + timedelta(hours=2):
                continue
            host = urlsplit(link).hostname or ""
            root = urlsplit(url).hostname or ""
            default_domain = root.removeprefix("www.")
            domains = feed_cfg.get("official_domains", [default_domain])
            publisher = feed_cfg.get("publisher") if any(host == d or host.endswith("." + d) for d in domains) else None
            articles.append(RawArticle(title, link, name, category, published_at,
                                       description[:1600], priority, publisher, source_key))
        logger.info("Source %-30s → %d usable items (of %d)", name, len(articles), len(entries))
        return articles

    except Exception as exc:
        logger.error("Failed to fetch feed '%s' (%s): %s", name, url, exc)
        return []


# ─── Public API ───────────────────────────────────────────────────────────────

def collect_articles(config_path: str | None = None, *, last_sent_at: datetime | None = None) -> list[RawArticle]:
    """
    Main entry point for the collector phase.

    Loads feed config, fetches sources with a small delay to be polite,
    applies editorial filters, and returns all fresh
    RawArticle objects sorted by publication date descending.
    """
    config = load_feed_config(config_path)
    settings = config.get("settings", {})
    feeds = config.get("feeds", [])
    exclusion_kw = [kw.lower() for kw in config.get("exclusion_keywords", [])]

    max_age_hours: int = int(settings.get("max_age_hours", 36))
    primary_window = int(settings.get("primary_lookback_hours", 72))
    catchup_limit = int(settings.get("max_catchup_hours", 168))
    if last_sent_at is not None:
        missed_hours = (datetime.now(timezone.utc) - last_sent_at).total_seconds() / 3600
        primary_window = max(primary_window, int(missed_hours) + 13)
    primary_window = min(primary_window, catchup_limit)
    max_per_feed: int = int(settings.get("max_per_feed", 30))
    timeout: int = int(settings.get("request_timeout", 15))
    user_agent: str = settings.get(
        "user_agent",
        "AI-Daily-Brief/1.0 (automated newsletter)",
    )

    all_articles: list[RawArticle] = []

    for feed_cfg in feeds:
        articles = _fetch_feed(
            feed_cfg=feed_cfg,
            max_age_hours=primary_window if feed_cfg.get("publisher") else max_age_hours,
            max_per_feed=max_per_feed,
            timeout=timeout,
            user_agent=user_agent,
        )

        # Apply exclusion keyword filter
        filtered = []
        for art in articles:
            combined = (art.title + " " + art.description).lower()
            if not relevant(art) or any(kw in combined for kw in exclusion_kw):
                logger.debug("Excluded by keyword: %s", art.title)
            else:
                filtered.append(art)

        all_articles.extend(filtered)
        # Small delay between feeds to avoid hammering servers
        time.sleep(0.3)

    # Sort by date descending (None dates go last)
    all_articles.sort(
        key=lambda a: a.published_at or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )

    logger.info("Collector complete: %d articles from %d feeds", len(all_articles), len(feeds))
    return all_articles
