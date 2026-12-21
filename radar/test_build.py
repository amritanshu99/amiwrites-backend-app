import json
import unittest
from unittest.mock import Mock

from build import SHOW, collect, discover, build, classify, sentences, target


class RadarTest(unittest.TestCase):
    def test_scraped_listing(self):
        markup = """<tr id="99" class="athing submission"><td><span class="titleline">
        <a href="https://example.org">Show HN: Data &amp; charts</a></span></td></tr>
        <span class="age" title="2026-12-21T12:00:00"></span>
        <span class="score">9 points</span><a href="item?id=99">4&nbsp;comments</a>"""
        rows = collect(lambda url: markup if url == SHOW else '{"hits":[]}')
        item, = discover(rows, 1797868839)
        self.assertEqual((item["title"], item["comments"], item["points"]), ("Data & charts", 4, 9))

    def test_fallback_and_deduplication(self):
        def get(url):
            if url == SHOW:
                raise TimeoutError("offline")
            return json.dumps({"hits": [dict(objectID=str(i), title=f"Show HN: Post {i}",
                         created_at_i=90, points=i, url="https://example.org") for i in range(3)]})
        self.assertEqual([r["id"] for r in discover(collect(get), 100)], ["2"])

    def test_unsafe_link_goes_to_discussion(self):
        for bad in ["javascript:alert(1)", "http://test.test", "https://a:b@test.test", None, "/link"]:
            self.assertEqual(target(bad, "12"), "https://news.ycombinator.com/item?id=12")

    def test_empty_inputs_never_replace_good_edition(self):
        with self.assertRaises(ValueError):
            build(lambda _: "unavailable", Mock(), 1)

    def test_topics_and_summary(self):
        self.assertEqual(classify("A better PostgreSQL driver", []), "data")
        self.assertEqual(classify("Debug Rust on Linux", []), "dev")
        self.assertEqual(sentences("<p>Join us at https://example.com/join/start/today.</p>"), [])

    def test_maker_excerpt_ignores_reviews(self):
        from build import maker_notes
        items = [{"id": "12", "comments": 9, "sourceText": ""}]
        feedback = {"id": 12, "author": "maker", "children": [
            {"created_at_i": 1, "author": "other", "text": "visitor"},
            {"created_at_i": 2, "author": "maker", "text": "owner"}]}
        maker_notes(items, lambda _: json.dumps(feedback))
        self.assertEqual(items[0]["sourceText"], "owner")

    def test_blob_compatible_with_384_dimensional_model(self):
        from encoder import pack, np
        self.assertEqual(len(pack(np.ones(384))), 512)
