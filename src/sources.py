"""Parse first-party newsrooms and release-note pages without guessing dates."""

from datetime import datetime, timezone
from hashlib import sha256
import re
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup


def _text(element):
    if not element:
        return ""
    value = element.get_text(" ", strip=True)
    return re.sub(r"\s+([.,;:])", r"\1", value)


def _date(value):
    value = value.strip()
    for pattern in ("%Y-%m-%d", "%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(value, pattern).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return None


def _short_title(text):
    if len(text) <= 150:
        return text
    return text[:147].rsplit(" ", 1)[0] + "…"


def _note_link(base, text, anchor=None):
    """Link to the specific entry when possible; hash the text for stable dedup."""
    prefix = "#" + quote(anchor or "", safe="-")
    excerpt = quote(text[:100], safe="").replace("-", "%2D")
    return base + prefix + ":~:text=" + excerpt


def _note(base, text, date, anchor=None):
    # Each bullet/content block has its own durable identity even when a
    # provider only gives one URL for the entire changelog.
    key = "note:" + urlsplit(base).netloc + ":" + sha256(text.lower().encode()).hexdigest()[:20]
    return _short_title(text), _note_link(base, text, anchor), date, text, key


def _newsroom(soup, base):
    for stamp in soup.select("article time, li time, a time"):
        date = _date(stamp.get("datetime") or _text(stamp))
        if not date:
            continue
        for card in stamp.parents:
            if card.name not in ("article", "li", "a") or len(card.select("time")) != 1:
                continue
            head = card.find(["h2", "h3", "h4"])
            link = head.find_parent("a") if head else None
            if not link or link not in card.descendants:
                link = card if card.name == "a" else card.find("a", href=re.compile(r"^/news/"))
            if not link or not link.get("href"):
                continue
            title = _text(head) or re.sub(r"^Read post:\s*", "", link.get("aria-label") or _text(link))
            if not title or title == _text(stamp) or len(title) < 10:
                continue
            paragraphs = [_text(p) for p in card.select("p") if not p.find("time")]
            description = " ".join(x for x in paragraphs if x and x != title)
            yield title, urljoin(base, link["href"]), date, description, None
            break


def _dated_changelog(soup, base):
    for heading in soup.select("h2[id], h3[id], h4[id]"):
        date = _date(_text(heading))
        if not date:
            continue
        for sibling in heading.next_siblings:
            name = getattr(sibling, "name", None)
            if name in ("h1", "h2", "h3", "h4"):
                break
            blocks = sibling.find_all("li", recursive=False) if name in ("ul", "ol") else [sibling] if name == "p" else []
            for block in blocks:
                text = _text(block)
                if len(text) >= 20:
                    yield _note(base, text, date, heading["id"])


def _openai_changelog(soup, base):
    for heading in soup.select("h3"):
        year = re.fullmatch(r"[A-Za-z]+, (20\d\d)", _text(heading))
        if not year:
            continue
        for body in heading.parent.select('[class*="ChangelogMarkdown"]'):
            row = body.parent.parent
            stamp = row.select_one('[data-variant="outline"]')
            date = _date(f"{_text(stamp)}, {year[1]}") if stamp else None
            blocks = body.find_all(["p", "li"], recursive=False)
            text = " ".join(_text(x) for x in blocks) if blocks else _text(body)
            if date and len(text) >= 20:
                yield _note(base, text, date)


def _markdown_changelog(content, base):
    day = None
    anchor = None
    bullet = []

    def entry(lines, day, anchor):
        raw = " ".join(lines)
        text = re.sub(r"\[([^\]]+)\]\([^\s)]+\)", r"\1", raw)
        text = " ".join(text.replace("**", "").replace("`", "").split())
        if day and len(text) >= 20:
            return _note(base, text, day, anchor)
        return None

    for line in content.splitlines():
        header = re.match(r'^#{1,4} (.+?)(?:\s+\{% id="([^"]+)" %\})?\s*$', line)
        if header or re.match(r"^[-*]\s+", line):
            pending = entry(bullet, day, anchor)
            if pending:
                yield pending
            bullet = []
        if header:
            day = _date(header[1])
            anchor = header[2]
        elif day and re.match(r"^[-*]\s+", line):
            bullet = [re.sub(r"^[-*]\s+", "", line)]
        elif bullet and line.startswith((" ", "\t")):
            bullet.append(line.strip())
    pending = entry(bullet, day, anchor)
    if pending:
        yield pending


def parse_page(content, url, source_format):
    """Return tuples of headline, link, UTC date, details, and stable source key."""
    parsed = urlsplit(url)
    base = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
    if source_format == "markdown_changelog":
        # The .md endpoint serves Markdown; published links point to the
        # normal human-readable documentation instead.
        return list(_markdown_changelog(content.decode("utf-8"), base.removesuffix(".md")))
    soup = BeautifulSoup(content, "html.parser")
    parser = {"newsroom": _newsroom, "dated_changelog": _dated_changelog,
              "openai_changelog": _openai_changelog}[source_format]
    return list(parser(soup, base))
