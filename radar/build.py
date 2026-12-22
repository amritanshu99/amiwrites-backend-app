"""Build a small, public AmiRadar edition. The crawler never follows a submission URL."""
import argparse
import datetime as dt
import html
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from encoder import Encoder, pack, np
from edition import MAX_ARCHIVE, WEEK

SHOW = "https://news.ycombinator.com/show"
NEW = "https://news.ycombinator.com/shownew"
API = "https://hn.algolia.com/api/v1/search_by_date?tags=show_hn&hitsPerPage=100"
TOPICS = {
    "ai": "Machine learning AI agents LLMs training models, RAG, inference and neural networks",
    "dev": "Developer tools for software engineers, command line, testing, programming languages, Git, debugging",
    "web": "Web development, JavaScript frontend React CSS HTML browsers and websites",
    "data": "Database, SQL, data engineering pipelines, analytics and charts",
    "science": "Scientific research, physics, space, robotics, neuroscience and mathematics",
    "hardware": "Electronics, DIY hardware, chips, circuits, sensors and embedded devices",
    "productivity": "Productivity, calendars, organizing tasks, documents, notes and email",
    "creative": "Design, creative tools, photography, games, music, pixel art or video editing",
}
SIGNALS = [
    ("ai", r"llms?|openai|gpt|mistral|llama|gemini|claude|codex|ai|rag|ml|mcp|ollama|hugging face|agentic|inference|tts|text[ -]to[ -]speech|speech[ -]to[ -]text|trained (?:a |an )?(?:[\w.]+ ){0,4}models?|coding agents?|machine learning|neural networks?|language models?|\d+b models?"),
    ("data", r"sql|sqlite|postgres\w*|mysql|databases?|datasets?|analytics|data engineering|vector (?:db|store)|bm25|duckdb|clickhouse"),
    ("hardware", r"arduino|esp32|raspberry pi|lidar|drones?|sensors?|chips?|hardware|microcontrollers?|firmware|modems?|embedded systems?"),
    ("science", r"neuro\w+|scienti\w+|research|physics|quantum|genome|telescope|astronomy|molecular|simulations?"),
    ("dev", r"code review|system design|terminal|cli|sdk|debug\w*|git|github actions|shell output|cve|rust|python|kubernetes|docker|developers?|apis?|linux|compilers?|devops|webhooks?|source code|utf-8|zlib|lz4"),
    ("creative", r"gif|puzzles?|games?|music|sketch\w*|photography|pixel art|design|videos?|piano|jazz|animation"),
    ("web", r"css|next\.js|react|html|frontend|vue|javascript|typescript|wasm|webgl|webgpu|browsers?|websites?|xpath"),
    ("productivity", r"calendar|e-?mails?|notes?|todos?|planner|reminders?|productivity|checklist|dictation"),
]


def clean(value):
    return " ".join(html.unescape(str(value or "")).split())


def fetch(url):
    req = Request(url, headers={"User-Agent": "AmiRadar/1.0 (+https://www.amiverse.in/radar)"})
    with urlopen(req, timeout=12) as res:
        return res.read(2_000_000).decode("utf8")


class ShowParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items = []
        self.row = None
        self.field = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if tag == "tr" and "athing" in classes:
            self.row = {"objectID": a.get("id"), "title": "", "points": 0, "num_comments": 0}
            self.items.append(self.row)
            self.field = None
        if self.row is None:
            return
        if tag == "span":
            if "titleline" in classes:
                self.field = "link"
            elif "score" in classes:
                self.field = "points"
            elif "age" in classes:
                try:
                    date = dt.datetime.fromisoformat(a["title"].split()[0])
                    self.row["created_at_i"] = int(date.replace(tzinfo=dt.timezone.utc).timestamp())
                except (KeyError, IndexError, ValueError):
                    pass
        if tag == "a":
            if self.field == "link":
                self.row["url"] = a.get("href")
                self.field = "title"
            elif a.get("href") == "item?id=" + str(self.row["objectID"]):
                self.field = "comments"

    def handle_data(self, data):
        if self.field == "title":
            self.row["title"] += data
        elif self.field == "comments" and "comment" in data:
            self.row["num_comments"] = int(re.match(r"\d+", data)[0]) if re.match(r"\d+", data) else 0
        elif self.field == "points" and data.split() and data.split()[0].isdigit():
            self.row["points"] = int(data.split()[0])

    def handle_endtag(self, tag):
        if tag in ("a", "span", "tr"):
            self.field = None


def target(raw, story_id):
    fallback = f"https://news.ycombinator.com/item?id={story_id}"
    try:
        if not isinstance(raw, str) or not raw.lower().startswith("https://"):
            return fallback
        u = urlsplit(raw)
        if (not u.hostname or "@" in u.netloc or "%" in u.netloc or u.port == 0
                or not u.netloc.isascii() or len(raw.encode("utf8")) > 500
                or "\\" in raw or re.search(r"[\x00-\x20\x7f]", raw)):
            return fallback
        # Keep route fragments for sites using hash-based navigation.
        return urlunsplit((u.scheme, u.netloc.lower(), u.path, u.query, u.fragment))
    except ValueError:
        return fallback


def project_key(url):
    """Ignore marketing parameters for comparison only. Leave the destination intact."""
    u = urlsplit(url)
    params = sorted((k, v) for k, v in parse_qsl(u.query, keep_blank_values=True)
                    if not k.lower().startswith("utm_") and k.lower() not in {"fbclid", "gclid"})
    route = u.fragment if u.fragment.startswith(("/", "!")) else ""
    return urlunsplit((u.scheme, u.netloc.removeprefix("www."), u.path.rstrip("/"), urlencode(params), route))


def valid_row(item):
    if not isinstance(item, dict):
        return False
    stamp = item.get("created_at_i")
    return (bool(re.fullmatch(r"[0-9]{1,12}", str(item.get("objectID", ""))))
            and type(stamp) is int and stamp > 0
            and isinstance(item.get("title"), str)
            and bool(re.match(r"^Show HN:\s*\S", item["title"], re.I))
            and all(n is None or (type(n) is int and 0 <= n <= 100_000_000)
                    for n in (item.get("points"), item.get("num_comments"))))


def collect(get=fetch, sources=(SHOW, API)):
    rows = {}
    for source in sources:
        try:
            content = get(source)
            if source in (SHOW, NEW):
                parser = ShowParser()
                parser.feed(content)
                items = parser.items
            else:
                items = json.loads(content)["hits"]
            if not isinstance(items, list):
                continue
            for item in items:
                if not valid_row(item):
                    continue
                sid = str(item["objectID"])
                previous = rows.get(sid, {})
                rows[sid] = {**item, "url": item.get("url") or previous.get("url"),
                             **{k: max(item.get(k) or 0, previous.get(k) or 0)
                                for k in ("points", "num_comments")}}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print("Source unavailable", source, type(exc).__name__, file=sys.stderr)
    return rows.values()


def discover(rows, now):
    out, unique = [], set()
    for row in sorted(filter(valid_row, rows), key=lambda x: (x.get("points") or 0, x["created_at_i"]), reverse=True):
        sid = str(row["objectID"])
        title = clean(re.sub(r"^Show HN:\s*", "", row["title"], flags=re.I))[:155]
        title_key = re.sub(r"\W", "", title).lower()
        url = target(row.get("url"), sid)
        key = project_key(url)
        stamp = int(row["created_at_i"])
        if (not title or key in unique or title_key in unique or
                stamp > now + 300 or stamp < now - WEEK):
            continue
        unique.update([key, title_key])
        out.append(dict(id=sid, title=title, url=url, published=stamp,
                        points=int(row.get("points") or 0), comments=int(row.get("num_comments") or 0),
                        sourceText=row["story_text"] if isinstance(row.get("story_text"), str) else ""))
    # Reserve space for launches before they have enough points to compete.
    recent = sorted(out, key=lambda x: x["published"], reverse=True)[:20]
    ids = {x["id"] for x in recent}
    selected = recent + [x for x in out if x["id"] not in ids][:40]
    return sorted(selected, key=lambda x: x["points"], reverse=True)


def classify(title, scores):
    for topic, pattern in SIGNALS:
        if re.search(r"\b(?:" + pattern + r")\b", title, re.I):
            return topic
    # Avoid guessing a category from a short, ambiguous project name.
    if len(title.split()) < 3:
        return "other"
    return list(TOPICS)[int(np.argmax(scores))] if float(max(scores)) > .24 else "other"


def sentences(source):
    if not isinstance(source, str):
        return []
    text = clean(re.sub(r"<[^>]*>", " ", source[:4000]))
    text = re.sub(r"^(?:hi|hello|hey) (?:hn|hacker news)[!,. —–-]*", "", text, flags=re.I)
    candidates = re.split(r"(?<=[.!?])\s+", text)
    return [s for s in candidates if 36 <= len(s) <= 185 and
            not re.match(r"^(?:thanks?\b|thank you\b|also\b|instead\b|yes\b|no[,!]|[>*-])", s, re.I) and
            not re.search(r"https?://|@|\b(?:subscribe|sign up|upvote|discount)\b", s, re.I)][:5]


def maker_notes(items, get):
    # Missing project descriptions often appear in a maker's comment. Only
    # consider the original submitter, never a random review or external site.
    budget = 12
    failures = 0
    for item in items:
        if sentences(item["sourceText"]) or not item["comments"]:
            continue
        if not budget or failures >= 3:
            break
        budget -= 1
        try:
            doc = json.loads(get("https://hn.algolia.com/api/v1/items/" + item["id"]))
            failures = 0
            if not isinstance(doc, dict):
                continue
            maker = doc.get("author")
            if not maker or str(doc.get("id")) != item["id"]:
                continue
            notes = [child for child in doc.get("children", [])
                     if isinstance(child, dict) and child.get("author") == maker
                     and isinstance(child.get("text"), str) and type(child.get("created_at_i")) is int]
            notes.sort(key=lambda c: c["created_at_i"])
            # The original submission may already have failed the similarity
            # threshold. Prefer fresh evidence from the maker when available.
            candidates = [*(note["text"] for note in notes), doc.get("text")]
            item["sourceText"] = next((s for s in candidates if sentences(s)),
                                      notes[0]["text"] if notes else "")
        except (OSError, ValueError, KeyError, TypeError):
            failures += 1


class ScoutAgent:
    """Use one extra public listing only when coverage or freshness falls short."""

    def __init__(self, get):
        self.get = get

    def run(self, now):
        rows = {str(r["objectID"]): r for r in collect(self.get)}
        projects = discover(rows.values(), now)
        recent = sum(p["published"] >= now - 86400 for p in projects)
        if len(projects) < 60 or recent < 10:
            for row in collect(self.get, (NEW,)):
                rows.setdefault(str(row["objectID"]), row)
            projects = discover(rows.values(), now)
        return projects


class EditorAgent:
    """Evaluate excerpts, look up missing evidence, and re-score before publication."""

    def __init__(self, get, model):
        self.get = get
        self.model = model

    def choose(self, items, vectors, anchors):
        options = [sentences(x.pop("sourceText")) for x in items]
        pool = [s for group in options for s in group]
        encoded = self.model.encode(pool) if pool else []
        offset = 0
        for item, choices in zip(items, options):
            if not choices:
                continue
            v = vectors[item["id"]]
            matches = encoded[offset:offset+len(choices)] @ v
            best = int(np.argmax(matches))
            if matches[best] > .20:
                item["summary"] = choices[best]
                if item["topic"] == "other":
                    # Only use a maker's own, relevant sentence as secondary evidence.
                    item["topic"] = classify(choices[best], anchors @ encoded[offset+best])
            offset += len(choices)

    def run(self, items):
        titles = self.model.encode([x["title"] for x in items])
        if (titles.shape != (len(items), 384) or not np.isfinite(titles).all()
                or np.any(np.linalg.norm(titles, axis=1) < 1e-6)):
            raise ValueError("Invalid project vectors. Keep the previous edition.")
        anchors = self.model.encode(list(TOPICS.values()))
        vectors = {}
        for item, v in zip(items, titles):
            vectors[item["id"]] = v
            item["embedding"] = pack(v)
            item["topic"] = classify(item["title"], anchors @ v)
            item["summary"] = ""
        self.choose(items, vectors, anchors)
        # Titles with a weak first excerpt get the same second chance as empty
        # submissions. Try popular threads and a few promising new launches.
        missing = [x for x in items if not x["summary"] and x["comments"]]
        recent = sorted(missing[9:], key=lambda x: x["published"], reverse=True)[:3]
        selected = missing[:9] + recent
        for item in selected:
            item["sourceText"] = ""
        maker_notes(selected, self.get)
        self.choose(selected, vectors, anchors)
        return items


def public_story(row, now):
    """Copy only public fields from a recent, compatible snapshot."""
    if not isinstance(row, dict):
        return None
    fields = ("id", "title", "url", "published", "points", "comments", "embedding", "topic", "summary")
    if not all(key in row for key in fields):
        return None
    if not all(isinstance(row[k], str) for k in ("id", "title", "url", "topic", "summary", "embedding")):
        return None
    if (not re.fullmatch(r"[0-9]{1,12}", row["id"])
            or not row["title"].strip() or len(row["title"]) > 155 or len(row["summary"]) > 185
            or any(0xD800 <= ord(c) <= 0xDFFF for c in row["title"] + row["summary"])
            or row["url"] != target(row["url"], row["id"])
            or row["topic"] not in (*TOPICS, "other")
            or not re.fullmatch(r"[A-Za-z0-9+/]{512}", row["embedding"])
            or any(type(row[k]) is not int or not 0 <= row[k] <= 100_000_000 for k in ("points", "comments"))
            or type(row["published"]) is not int or not max(1, now - WEEK) <= row["published"] <= now + 300):
        return None
    return {k: row[k] for k in fields}


def recent_archive(previous, stories, now):
    """Keep a single flat week of projects. The latest edition wins all ties."""
    if not isinstance(previous, dict) or previous.get("version") != 1:
        return []
    ids, urls, titles = set(), set(), set()

    def unseen(row):
        key = project_key(row["url"])
        title = re.sub(r"\W", "", row["title"]).lower()
        if row["id"] in ids or key in urls or title in titles:
            return False
        ids.add(row["id"])
        urls.add(key)
        titles.add(title)
        return True

    for row in stories:
        unseen(row)
    archive = []
    for name, limit in (("stories", 100), ("archive", MAX_ARCHIVE)):
        rows = previous.get(name)
        if isinstance(rows, list):
            for raw in rows[:limit]:
                row = public_story(raw, now)
                if row and unseen(row):
                    archive.append(row)
    return sorted(archive, key=lambda s: s["published"], reverse=True)[:MAX_ARCHIVE]


def build(get, model, now, previous=None):
    """Orchestrate public collection and editing with no account or write access."""
    items = ScoutAgent(get).run(now)
    if len(items) < 5:
        raise ValueError("Too few valid projects. Keep the previous edition.")
    if max(item["published"] for item in items) < now - 36 * 3600:
        raise ValueError("Stale sources. Keep the previous edition.")
    stories = EditorAgent(get, model).run(items)
    if not all(public_story(row, now) for row in stories):
        raise ValueError("Invalid public story. Keep the previous edition.")
    return {"version": 1, "generated": now, "stories": stories,
            "archive": recent_archive(previous, stories, now)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--previous", type=Path, help="Public edition to carry forward for up to seven days")
    parser.add_argument("--models", type=Path, default=Path.home() / ".cache/amiradar")
    args = parser.parse_args()
    previous = json.loads(args.previous.read_text()) if args.previous else None
    feed = build(fetch, Encoder(args.models), int(time.time()), previous)
    data = (json.dumps(feed, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    if len(data) > 900_000:
        raise ValueError("Snapshot exceeds the public feed budget. Keep the previous edition.")
    args.output.write_bytes(data)
    print("Built", len(feed["stories"]), "current projects and", len(feed["archive"]), "from earlier editions")
