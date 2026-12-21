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
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen

from encoder import Encoder, pack, np

SHOW = "https://news.ycombinator.com/show"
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
    ("ai", r"llms?|openai|gpt|mistral|llama|gemini|claude|codex|ai|rag|ml|ollama|hugging face|agentic|inference"),
    ("data", r"sql|sqlite|postgres\w*|mysql|databases?|datasets?|analytics"),
    ("hardware", r"arduino|esp32|raspberry pi|lidar|drones?|sensors?|chips?|hardware|microcontrollers?|firmware"),
    ("science", r"neuro\w+|scienti\w+|research|physics|quantum|genome|telescope|astronomy"),
    ("web", r"css|next\.js|react|html|frontend|vue|javascript|wasm|webgl|webgpu"),
    ("dev", r"code review|terminal|cli|sdk|debug\w*|git|rust|python|kubernetes|docker|developers?|apis?|linux"),
    ("creative", r"gif|puzzles?|games?|music|sketch\w*|photography|pixel art|design|videos?"),
    ("productivity", r"calendar|e-?mail|notes?|todos?|planner|reminders?|productivity"),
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
        u = urlsplit(raw or "")
        if (u.scheme != "https" or not u.hostname or u.username or u.password
                or len(raw) > 500 or "\\" in raw or re.search(r"[\x00-\x20]", raw)):
            return fallback
        return urlunsplit((u.scheme, u.netloc.lower(), u.path, u.query, ""))
    except ValueError:
        return fallback


def collect(get=fetch):
    # A single listing request per edition. The public API can stand in if markup changes.
    rows = {}
    for source in (SHOW, API):
        try:
            content = get(source)
            if source == SHOW:
                parser = ShowParser()
                parser.feed(content)
                items = parser.items
            else:
                items = json.loads(content)["hits"]
            for item in items:
                sid = str(item.get("objectID", ""))
                if (sid.isdigit() and len(sid) <= 12 and item.get("created_at_i")
                        and re.match(r"^Show HN:", item.get("title") or "", re.I)):
                    rows[sid] = item
        except (OSError, ValueError, KeyError) as exc:
            print("Source unavailable", source, type(exc).__name__, file=sys.stderr)
    return rows.values()


def discover(rows, now):
    out, unique = [], set()
    for row in sorted(rows, key=lambda x: x.get("points") or 0, reverse=True):
        sid = str(row["objectID"])
        title = clean(re.sub(r"^Show HN:\s*", "", row["title"], flags=re.I))[:155]
        title_key = re.sub(r"\W", "", title).lower()
        url = target(row.get("url"), sid)
        key = url.rstrip("/")
        stamp = int(row["created_at_i"])
        if (not title or key in unique or title_key in unique or
                stamp > now + 300 or stamp < now - 7 * 86400):
            continue
        unique.update([key, title_key])
        out.append(dict(id=sid, title=title, url=url, published=stamp,
                        points=int(row.get("points") or 0), comments=int(row.get("num_comments") or 0),
                        sourceText=row.get("story_text") or ""))
    return out[:60]


def classify(title, scores):
    for topic, pattern in SIGNALS:
        if re.search(r"\b(?:" + pattern + r")\b", title, re.I):
            return topic
    return list(TOPICS)[int(np.argmax(scores))] if float(max(scores)) > .24 else "other"


def sentences(source):
    text = clean(re.sub(r"<[^>]*>", " ", source[:4000]))
    text = re.sub(r"^(?:hi|hello|hey) (?:hn|hacker news)[!,. ]*", "", text, flags=re.I)
    candidates = re.split(r"(?<=[.!?])\s+", text)
    return [s for s in candidates if 36 <= len(s) <= 185 and
            not re.search(r"https?://|@|\b(?:subscribe|sign up|upvote|discount)\b", s, re.I)][:5]


def maker_notes(items, get):
    # Missing project descriptions often appear in a maker's comment. Only
    # consider the original submitter, never a random review or external site.
    budget = 12
    for item in items:
        if item["sourceText"] or not item["comments"]:
            continue
        if not budget:
            break
        budget -= 1
        try:
            doc = json.loads(get("https://hn.algolia.com/api/v1/items/" + item["id"]))
            maker = doc.get("author")
            if not maker or str(doc.get("id")) != item["id"]:
                continue
            notes = [child for child in doc.get("children", [])
                     if child.get("author") == maker and child.get("text")]
            first = min(notes, key=lambda c: c["created_at_i"], default={})
            item["sourceText"] = doc.get("text") or first.get("text", "")
        except (OSError, ValueError, KeyError, TypeError):
            continue


def enrich(items, model):
    # Extract the author's most relevant sentence. Leave terse listings title-only.
    vectors = model.encode([x["title"] for x in items])
    anchors = model.encode(list(TOPICS.values()))
    options = [sentences(x.pop("sourceText")) for x in items]
    pool = [s for group in options for s in group]
    encoded = model.encode(pool) if pool else []
    offset = 0
    for item, v, choices in zip(items, vectors, options):
        item["embedding"] = pack(v)
        item["topic"] = classify(item["title"], anchors @ v)
        item["summary"] = ""
        if choices:
            matches = encoded[offset:offset+len(choices)] @ v
            if max(matches) > .20:
                item["summary"] = choices[int(np.argmax(matches))]
            offset += len(choices)
    return items


def build(get, model, now):
    items = discover(collect(get), now)
    if len(items) < 5:
        raise ValueError("Too few valid projects. Keep the previous edition.")
    maker_notes(items, get)
    return {"version": 1, "generated": now, "stories": enrich(items, model)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--models", type=Path, default=Path.home() / ".cache/amiradar")
    args = parser.parse_args()
    feed = build(fetch, Encoder(args.models), int(time.time()))
    args.output.write_text(json.dumps(feed, ensure_ascii=False, separators=(",", ":")) + "\n")
    print("Published", len(feed["stories"]), "projects")
