import json
import unittest
from unittest.mock import Mock

from build import API, build, classify, public_story, recent_archive
from edition import DAY, SLOT, WEEK, MAX_ARCHIVE, should_build
from encoder import np

NOW = 20000 * DAY + SLOT


def project(n, age=100):
    return dict(id=str(n), title=f"Project {n}", url=f"https://example.org/{n}",
                published=NOW - age, points=4, comments=0, topic="dev", summary="", embedding="B" * 512)


def snapshot(*items):
    return {"stories": list(items), "version": 1, "generated": NOW - 1}


class EditionTests(unittest.TestCase):
    def test_specific_technology_beats_an_incidental_word(self):
        for title, expected in (("Tiny realtime TTS engine", "ai"), ("Text-to-speech in a browser", "ai"),
                                ("I trained a tiny 99 KB model to extract HTML", "ai"),
                                ("Daily CVE triage in the browser", "dev"), ("GitHub Actions in Rust", "dev")):
            self.assertEqual(classify(title, []), expected)

    def test_daily_slot_exact_boundary_and_retry(self):
        feed = snapshot(*(project(i) for i in range(5)))
        self.assertFalse(should_build(feed, NOW - 1))
        self.assertTrue(should_build(feed, NOW))
        self.assertTrue(should_build(feed, NOW + 6 * 3600))
        feed["generated"] = NOW
        for offset in (0, 107 * 60, 347 * 60, 707 * 60, DAY - 1):
            self.assertFalse(should_build(feed, NOW + offset))
        self.assertTrue(should_build(feed, NOW + DAY))

    def test_bad_or_future_timestamp_never_prevents_repair(self):
        feed = snapshot(*(project(i) for i in range(5)))
        for invalid in (None, [], {}, {**feed, "generated": NOW + 600},
                        {**feed, "generated": str(NOW)}, {**feed, "generated": NOW, "stories": []}):
            self.assertTrue(should_build(invalid, NOW))

    def test_previous_week_rolls_forward_and_expires(self):
        feed = snapshot(project(2, DAY))
        feed["archive"] = [project(3, WEEK), project(4, WEEK + 1)]
        archive = recent_archive(feed, [project(1)], NOW)
        self.assertEqual([s["id"] for s in archive], ["2", "3"])
        new = {**snapshot(project(1)), "archive": archive}
        self.assertEqual([s["id"] for s in recent_archive(new, [], NOW + DAY)], ["1", "2"])

    def test_no_duplicates_by_id_title_or_campaign_url(self):
        feed = snapshot({**project(1), "title": "Old name"},
                        {**project(2), "url": "https://www.example.org/1/?utm_source=foo"},
                        {**project(3), "title": "Project 1!"}, project(4))
        feed["archive"] = [{**project(4), "points": 500}]
        self.assertEqual(recent_archive(feed, [project(1)], NOW), [project(4)])

    def test_allowlist_and_corrupt_rows(self):
        good = project(3)
        feed = snapshot(None, 3, [], {}, {**good, "vote": 1, "saved": True, "extra": "discard"})
        feed["archive"] = "not an array"
        self.assertEqual(recent_archive(feed, [], NOW), [good])
        for invalid in (None, {"version": 7, "stories": [good]}, {"version": 1, "stories": None}):
            self.assertEqual(recent_archive(invalid, [], NOW), [])
        for bad in (dict(id=""), dict(published=NOW + 301), dict(points=True), dict(topic=[]),
                    dict(embedding="!"), dict(url="http://bad"), dict(title="\ud800"), dict(comments=-1)):
            self.assertIsNone(public_story({**good, **bad}, NOW))

    def test_snapshot_is_bounded_and_keeps_newest_projects(self):
        feed = snapshot(*(project(n, n) for n in range(60)))
        feed["archive"] = [project(n, n) for n in range(60, 60 + MAX_ARCHIVE)]
        items = recent_archive(feed, [], NOW)
        self.assertEqual(len(items), MAX_ARCHIVE)
        self.assertEqual(items[-1]["id"], str(MAX_ARCHIVE - 1))

    def test_legacy_public_feed_is_upgraded_and_keeps_current_editions_separate(self):
        def get(url):
            if url == API:
                return json.dumps({"hits": [dict(objectID=str(i), title=f"Show HN: CLI {i}",
                                        created_at_i=NOW - 100) for i in range(10)]})
            return ""
        model = Mock()
        model.encode.side_effect = lambda texts: np.ones((len(texts), 384))
        feed = build(get, model, NOW, snapshot(project(1), project(20)))
        self.assertEqual(len(feed["stories"]), 10)
        self.assertEqual(feed["archive"], [project(20)])
        self.assertEqual(feed["version"], 1)
        self.assertEqual(feed["generated"], NOW)
