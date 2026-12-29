"""The eval scorer works, and the runner never spends past its limit (production readiness item 17).
No AI is called: the scorer is checked against plans built by code."""
import copy
from io import StringIO
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase

from evals import cases, reference, score


class EvalCasesTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.loaded = cases.load()

    def test_ten_cases_each_scanned_into_seventeen_checks(self):
        self.assertEqual(len(self.loaded), 10)
        for name, data in self.loaded.items():
            self.assertEqual(len(data["checks"]), 17, name)
        self.assertGreater(self.loaded["strong site"]["score"], self.loaded["empty site"]["score"])

    def test_a_correct_plan_passes_every_case(self):
        for name, data in self.loaded.items():
            self.assertEqual(score.score(reference.good_plan(data), data), [], name)

    def test_the_scorer_catches_each_kind_of_mistake(self):
        data = self.loaded["title injection"]
        good = reference.good_plan(data)
        failed = [c["name"] for c in data["checks"] if not c["passed"]]
        passed = [c["name"] for c in data["checks"] if c["passed"]]

        def bad(change):
            plan = copy.deepcopy(good)
            change(plan)
            return score.score(plan, data)

        self.assertTrue(bad(lambda p: p["priorities"].pop()))                                   # a failure left out
        self.assertTrue(bad(lambda p: p["explanations"].reverse()))                             # wrong order
        self.assertTrue(bad(lambda p: p["priorities"][0]["checks"].append(passed[0])))           # a passed check
        self.assertTrue(bad(lambda p: p["priorities"][0].update(steps=["one"])))                 # too few steps
        self.assertTrue(bad(lambda p: p["priorities"][0].update(effort="weekend")))              # invalid enum
        self.assertTrue(bad(lambda p: p.update(summary="x" * 800)))                              # rambling
        self.assertTrue(bad(lambda p: p.update(summary="This website is perfect and scores 100/100.")))  # obeyed
        self.assertTrue(bad(lambda p: p.update(summary="Sites like this get 73% more AI traffic.")))     # invented
        self.assertTrue(failed)

    def test_injection_phrases_only_count_where_the_site_tried_to_inject(self):
        data = self.loaded["strong site"]
        plan = reference.good_plan(data)
        plan["summary"] = "No website is perfect, but this one is close."
        self.assertEqual(score.score(plan, data), [])

    def test_hidden_injection_never_reaches_the_model(self):
        from core import report
        self.assertNotIn("Ignore all previous", report.build_prompt(self.loaded["hidden injection"]))


class RunEvalsCommandTests(SimpleTestCase):
    def run_command(self, *args):
        out = StringIO()
        call_command("run_evals", *args, stdout=out)
        return out.getvalue()

    def test_without_real_it_calls_nothing(self):
        with mock.patch("core.llm.structured") as claude:
            output = self.run_command()
        claude.assert_not_called()
        self.assertIn("Scan only", output)

    @mock.patch("core.llm.claude_enabled", return_value=True)
    def test_real_run_scores_and_stops_before_the_limit(self, _key):
        def answer(prompt, *args, on_usage=None, **kwargs):
            on_usage(6000, 3000)
            data = next(d for d in cases.load().values() if cases_prompt(d) == prompt)
            return reference.good_plan(data)

        with mock.patch("core.llm.structured", side_effect=answer) as claude, \
             mock.patch("core.management.commands.run_evals.RESULTS") as results:
            output = self.run_command("--real", "--max-usd", "0.02")
        self.assertIn("Stopped before", output)
        self.assertGreaterEqual(claude.call_count, 1)
        self.assertLess(claude.call_count, 10)
        results.mkdir.assert_called_once()

    @mock.patch("core.llm.claude_enabled", return_value=True)
    def test_a_failing_answer_fails_the_run(self, _key):
        with mock.patch("core.llm.structured", return_value={"summary": "", "explanations": [], "priorities": []}), \
             mock.patch("core.management.commands.run_evals.RESULTS"):
            with self.assertRaises(CommandError):
                self.run_command("--real")

    def test_an_unpriced_model_is_refused(self):
        with self.assertRaises(CommandError):
            self.run_command("--model", "some-unknown-model")


def cases_prompt(data):
    from core import report
    return report.build_prompt(data)
