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

    def test_bad_rows_do_not_poison_other_launches(self):
        good = dict(objectID="1", title="Show HN: Open tool", created_at_i=100, points=12)
        hits = [None, {}, [], good, *({**good, **fields} for fields in (
            {"points": "12"}, {"title": []}, {"created_at_i": 1.5},
            {"num_comments": -1}, {"objectID": "٣"}, {"points": True}))]
        result = discover(collect(lambda url: "" if url == SHOW else json.dumps({"hits": hits})), 200)
        self.assertEqual([x["id"] for x in result], ["1"])

    def test_unsafe_address_and_hash_routes(self):
        for url in ["https://site.com:bad", "https://example.org:65536", "https://exa%mple.com", [], 3]:
            self.assertEqual(target(url, "42"), "https://news.ycombinator.com/item?id=42")
        self.assertEqual(target("https://Site.com/#/apps/1", "42"), "https://site.com/#/apps/1")

    def test_campaign_duplicates_keep_best_version_and_distinct_apps(self):
        urls = ["https://www.site.com/?a=1&utm_source=hn", "https://site.com?a=1",
                "https://site.com?a=2", "https://site.com/#/app", "https://site.com/#/app2"]
        rows = [dict(objectID=str(i), title=f"Show HN: Project {i}",
                     created_at_i=100, points=i, url=url) for i, url in enumerate(urls)]
        self.assertEqual([x["id"] for x in discover(rows, 200)], ["4", "3", "2", "1"])

    def test_recent_and_popular_projects_have_space(self):
        rows = [dict(objectID=str(i), title=f"Show HN: Project {i}", created_at_i=i, points=101-i)
                for i in range(1, 101)]
        result = discover(rows, 200)
        self.assertEqual(len(result), 60)
        self.assertEqual({int(x["id"]) for x in result}, set(range(1, 41)) | set(range(81, 101)))

    def test_stale_source_does_not_get_a_new_timestamp(self):
        hits = [dict(objectID=str(i), title=f"Show HN: Project {i}", created_at_i=100) for i in range(7)]
        with self.assertRaisesRegex(ValueError, "Stale"):
            build(lambda url: "" if url == SHOW else json.dumps({"hits": hits}), Mock(), 180000)

    def test_topic_priority_for_ambiguous_launches(self):
        for title, topic in [("A system design interview practice platform", "dev"),
                             ("A bug reporter for coding agents", "ai"),
                             ("Live MCP servers", "ai"), ("Open-source game running in a browser", "creative"),
                             ("A molecular simulation", "science"), ("DuckDB in the browser", "data")]:
            self.assertEqual(classify(title, []), topic)

    def test_editor_retries_when_first_maker_comment_is_noise(self):
        from build import maker_notes
        item = {"id": "2", "comments": 2, "sourceText": "https://example.org"}
        excerpt = "The application lets developers inspect requests in real time."
        doc = {"id": 2, "author": "owner", "children": [
            None, {"author": "other", "text": "I built a different app that opens files much faster.", "created_at_i": 1},
            {"author": "owner", "text": "Thanks for the kind words and for testing it today.", "created_at_i": 2},
            {"author": "owner", "text": excerpt, "created_at_i": 3}]}
        maker_notes([item], lambda _: json.dumps(doc))
        self.assertEqual(item["sourceText"], excerpt)

    def test_scout_recovers_when_both_primary_sources_are_empty(self):
        from build import NEW, ScoutAgent
        calls = []
        def get(url):
            calls.append(url)
            if url != NEW:
                return "" if url == SHOW else '{"hits":[]}'
            return "".join(f'<tr class="athing" id="{i}"><span class="titleline">'
                           f'<a href="https://site.com/{i}">Show HN: Launch {i}</a></span>'
                           '<span class="age" title="2026-12-21T12:00:00"></span></tr>' for i in range(6))
        projects = ScoutAgent(get).run(1797868839)
        self.assertEqual(len(projects), 6)
        self.assertEqual(calls[-1], NEW)
        self.assertEqual(len(calls), 3)

    def test_scout_stops_once_coverage_and_freshness_are_met(self):
        from build import API, ScoutAgent
        hits = [dict(objectID=str(i), title=f"Show HN: Project {i}", created_at_i=i) for i in range(1, 70)]
        get = Mock(side_effect=lambda url: json.dumps({"hits": hits}) if url == API else "")
        self.assertEqual(len(ScoutAgent(get).run(200)), 60)
        self.assertEqual(get.call_count, 2)

    def test_editor_rechecks_low_relevance_and_keeps_verified_sentences(self):
        from build import EditorAgent
        from encoder import np
        def vectorize(texts):
            return np.array([np.eye(1, 384, int("irrelevant" in s))[0] for s in texts])
        model = Mock()
        model.encode.side_effect = vectorize
        useful = "My local tool detects syntax errors in Python scripts."
        article = {"id": 23, "author": "me", "text": "A long but irrelevant greeting to the community.", "children": [
            {"author": "me", "created_at_i": 1, "text": useful}]}
        get = Mock(return_value=json.dumps(article))
        editor = EditorAgent(get, model)
        stories = editor.run([
            {"id": "23", "title": "FreshProject", "comments": 1, "sourceText": "A long but irrelevant greeting to the community."},
            {"id": "24", "title": "Dev Tool", "comments": 1, "sourceText": useful}])
        self.assertEqual(stories[0]["summary"], useful)
        self.assertEqual(stories[0]["topic"], "dev")
        self.assertTrue(all("sourceText" not in s for s in stories))
        get.assert_called_once_with("https://hn.algolia.com/api/v1/items/23")

    def test_editor_stops_repeated_failed_lookups(self):
        from build import maker_notes
        get = Mock(side_effect=TimeoutError())
        items = [dict(id=str(i), comments=1, sourceText="") for i in range(14)]
        maker_notes(items, get)
        self.assertEqual(get.call_count, 3)

    def test_invalid_model_output_cannot_replace_feed(self):
        from build import EditorAgent
        from encoder import np
        for values in [np.zeros((1, 384)), np.ones((1, 32)), np.full((1, 384), np.nan)]:
            model = Mock()
            model.encode.return_value = values
            with self.assertRaisesRegex(ValueError, "Invalid project vectors"):
                EditorAgent(Mock(), model).run([{"title": "Example"}])
