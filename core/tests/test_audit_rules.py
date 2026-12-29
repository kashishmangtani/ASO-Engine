"""The 17 audit checks, the score and the file readers (production readiness item 19).

Every check is tested on a page that passes, one that fails, and the boundary between them. Pages are scanned
by the real scanner with no network (evals/cases.scan)."""
from django.test import SimpleTestCase

from core import auditor
from evals.cases import scan

WORDS = "<p>" + "word " * 320 + "</p>"


def page(body="", head="", title="A good page title for a dental clinic", desc="d" * 100):
    return f"<html><head><title>{title}</title><meta name='description' content='{desc}'>{head}</head><body>{body}</body></html>"


def result(name, html=None, **files):
    data = scan(html if html is not None else page(WORDS), **files)
    return next(c for c in data["checks"] if c["name"] == name)


def passes(name, html=None, **files):
    return result(name, html, **files)["passed"]


class CrawlerAccessTests(SimpleTestCase):
    def test_no_robots_file_allows_every_bot(self):
        self.assertTrue(passes("AI search bots allowed in robots.txt"))
        self.assertTrue(passes("AI training bots allowed"))

    def test_blocking_a_search_bot_fails_and_names_it(self):
        check = result("AI search bots allowed in robots.txt", robots="User-agent: PerplexityBot\nDisallow: /\n")
        self.assertFalse(check["passed"])
        self.assertIn("PerplexityBot", check["detail"])
        self.assertTrue(check["fix"])

    def test_blocking_everyone_blocks_search_and_training(self):
        robots = "User-agent: *\nDisallow: /\n"
        self.assertFalse(passes("AI search bots allowed in robots.txt", robots=robots))
        self.assertFalse(passes("AI training bots allowed", robots=robots))

    def test_blocking_only_training_bots_keeps_search(self):
        robots = "User-agent: GPTBot\nDisallow: /\nUser-agent: CCBot\nDisallow: /\n"
        self.assertTrue(passes("AI search bots allowed in robots.txt", robots=robots))
        check = result("AI training bots allowed", robots=robots)
        self.assertFalse(check["passed"])
        self.assertIn("GPTBot", check["detail"])

    def test_blocking_another_folder_does_not_count(self):
        self.assertTrue(passes("AI search bots allowed in robots.txt", robots="User-agent: *\nDisallow: /admin/\n"))

    def test_garbage_robots_file_is_treated_as_allowing(self):
        self.assertTrue(passes("AI search bots allowed in robots.txt", robots="<html>not a robots file</html>"))

    def test_llms_txt_needs_more_than_50_characters(self):
        self.assertFalse(passes("llms.txt present"))
        self.assertFalse(passes("llms.txt present", llms="x" * 50))
        self.assertTrue(passes("llms.txt present", llms="x" * 51))

    def test_sitemap_must_look_like_xml(self):
        self.assertFalse(passes("XML sitemap"))
        self.assertFalse(passes("XML sitemap", sitemap="just text"))
        self.assertTrue(passes("XML sitemap", sitemap="<urlset></urlset>"))


class StructuredDataTests(SimpleTestCase):
    def ld(self, *objects):
        return "".join(f'<script type="application/ld+json">{o}</script>' for o in objects)

    def test_json_ld_types_are_found_in_lists_and_nested_objects(self):
        head = self.ld('{"@type":["Dentist","Organization"],"founder":{"@type":"Person"}}',
                       '[{"@type":"FAQPage"}]', '{"@graph":[{"@type":"WebSite"}]}')
        data = scan(page(WORDS, head=head))
        self.assertEqual(data["schema"], ["Dentist", "FAQPage", "Organization", "Person", "WebSite"])

    def test_broken_json_ld_is_ignored_not_fatal(self):
        check = result("Schema.org JSON-LD present", page(WORDS, head=self.ld("{broken", '{"@type":"Organization"}')))
        self.assertTrue(check["passed"])

    def test_no_schema_fails(self):
        self.assertFalse(passes("Schema.org JSON-LD present"))

    def test_missing_schema_types_are_suggested(self):
        check = result("Schema.org JSON-LD present", page(WORDS, head=self.ld('{"@type":"WebSite"}')))
        self.assertIn("consider adding: FAQPage, Organization", check["detail"])

    def test_faq_passes_with_schema_or_two_question_headings(self):
        self.assertTrue(passes("FAQ schema or Q&A headings", page(WORDS, head=self.ld('{"@type":"FAQPage"}'))))
        self.assertFalse(passes("FAQ schema or Q&A headings", page(WORDS + "<h2>How much is it?</h2>")))
        # A question mark, or a question word (what, how, does, is...) at the start.
        self.assertTrue(passes("FAQ schema or Q&A headings",
                               page(WORDS + "<h2>How much is it?</h2><h3>Does it hurt</h3>")))
        self.assertFalse(passes("FAQ schema or Q&A headings", page(WORDS + "<h2>Prices</h2><h3>Opening hours</h3>")))


class ContentTests(SimpleTestCase):
    def test_server_rendered_text_needs_300_words_outside_scripts(self):
        # The one-word title counts as visible text too.
        self.assertTrue(passes("Server-rendered text (no JS needed)", page("<p>" + "w " * 299 + "</p>", title="T")))
        self.assertFalse(passes("Server-rendered text (no JS needed)", page("<p>" + "w " * 298 + "</p>", title="T")))
        self.assertFalse(passes("Server-rendered text (no JS needed)",
                                page("<script>" + "w " * 999 + "</script><div id='app'></div>", title="T")))

    def test_exactly_one_h1(self):
        self.assertFalse(passes("Single clear H1", page(WORDS)))
        self.assertTrue(passes("Single clear H1", page("<h1>One</h1>" + WORDS)))
        self.assertFalse(passes("Single clear H1", page("<h1>One</h1><h1>Two</h1>" + WORDS)))

    def test_three_sub_headings(self):
        self.assertFalse(passes("Logical sub-headings (H2/H3)", page("<h2>a</h2><h3>b</h3>" + WORDS)))
        self.assertTrue(passes("Logical sub-headings (H2/H3)", page("<h2>a</h2><h3>b</h3><h2>c</h2>" + WORDS)))

    def test_lists_or_tables(self):
        self.assertFalse(passes("Lists or tables"))
        for tag in ("ul", "ol", "table"):
            self.assertTrue(passes("Lists or tables", page(f"<{tag}></{tag}>" + WORDS)), tag)

    def test_statistics_need_three_numeric_facts(self):
        self.assertFalse(passes("Statistics & concrete facts", page(WORDS + "<p>Founded 2011. ₹800 a visit.</p>")))
        self.assertTrue(passes("Statistics & concrete facts",
                               page(WORDS + "<p>Founded 2011. ₹800 a visit. 4.8 stars from 1,200 reviews.</p>")))

    def test_external_citations_count_other_domains_only(self):
        same = "<a href='/about'>a</a><a href='https://site.example/x'>b</a>"
        self.assertFalse(passes("Cites external sources", page(same + "<a href='https://nhs.uk'>n</a>" + WORDS)))
        self.assertTrue(passes("Cites external sources",
                               page(same + "<a href='https://nhs.uk'>n</a><a href='https://who.int'>w</a>" + WORDS)))


class TrustAndMetadataTests(SimpleTestCase):
    def test_author_signals(self):
        self.assertFalse(passes("Author / expert attribution"))
        self.assertTrue(passes("Author / expert attribution", page(WORDS, head="<meta name='author' content='Dr A'>")))
        self.assertTrue(passes("Author / expert attribution", page("<a rel='author' href='/dr'>Dr</a>" + WORDS)))

    def test_freshness_signals(self):
        self.assertFalse(passes("Freshness date shown"))
        self.assertTrue(passes("Freshness date shown", page("<time datetime='2026-01-01'>1 Jan</time>" + WORDS)))
        self.assertTrue(passes("Freshness date shown", page(WORDS + "<p>Updated on March 3, 2026</p>")))

    def test_title_length_boundaries(self):
        for length, expected in ((29, False), (30, True), (65, True), (66, False)):
            self.assertEqual(passes("Title tag (30–65 chars)", page(WORDS, title="t" * length)), expected, length)

    def test_meta_description_boundaries(self):
        for length, expected in ((69, False), (70, True), (160, True), (161, False)):
            self.assertEqual(passes("Meta description (70–160 chars)", page(WORDS, desc="d" * length)), expected, length)

    def test_https(self):
        self.assertTrue(passes("HTTPS"))
        data = scan(page(WORDS), url="http://site.example/")
        self.assertFalse(next(c for c in data["checks"] if c["name"] == "HTTPS")["passed"])


class ScoreTests(SimpleTestCase):
    def test_weights_total_100_and_every_check_has_a_question(self):
        data = scan(page(WORDS))
        self.assertEqual(len(data["checks"]), 17)
        self.assertEqual(sum(c["weight"] for c in data["checks"]), 100)
        for c in data["checks"]:
            self.assertIn(c["name"], auditor.CHECK_QUESTIONS)
            self.assertEqual(bool(c["fix"]), not c["passed"], c["name"])

    def test_score_is_the_share_of_weight_passed(self):
        data = scan(page(WORDS))
        got = sum(c["weight"] for c in data["checks"] if c["passed"])
        self.assertEqual(data["score"], round(100 * got / 100))

    def test_summary_groups_points_by_category_in_order(self):
        data = scan(page(WORDS))
        groups = auditor.summarise(data["checks"])
        self.assertEqual([g["name"] for g in groups],
                         ["Crawler access", "Structured data", "Content", "Trust (E-E-A-T)", "Metadata"])
        self.assertEqual(sum(g["total"] for g in groups), 100)
        self.assertEqual(sum(g["got"] for g in groups), data["score"])

    def test_an_error_page_scores_nothing_and_says_why(self):
        missing = scan.__globals__["httpx"].Response(404, content=b"")
        from unittest import mock
        with mock.patch("evals.cases._response", return_value=missing):
            data = scan(page(WORDS))
        self.assertEqual((data["score"], data["checks"]), (0, []))
        self.assertIn("404", data["error"])
