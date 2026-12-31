"""No model, network, media, publishing or notification activity."""
import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from pydantic import BaseModel
import yaml

from tfs import llm

ROOT = Path(__file__).resolve().parents[1]
PASS = '{"approved":true}'
FIX = '{"approved":false,"correction":"fix the count"}'
CAP = "Claude AI usage limit reached|1790000000"


class Record(BaseModel):
    count: int


class Relay(unittest.TestCase):
    def setUp(self):
        def mock(p):
            self.addCleanup(p.stop)
            return p.start()
        mock(patch.dict(os.environ, {
            "GITHUB_REPOSITORY": "cloudstrive6/tfs-social-media-and-video-automation",
            "GITHUB_REF": "refs/heads/main", "SUBSCRIPTION_DISPATCH_TOKEN": "fixture",
            "RELAY_SOURCE_TOKEN": "fixture", "ANTHROPIC_API_KEY": "unused",
            "CLAUDE_CODE_OAUTH_TOKEN": "fixture", "YOUTUBE_CLIENT_SECRET": "unused"}))
        mock(patch.object(llm.shutil, "which", return_value="claude"))
        mock(patch.object(llm, "style_bible", return_value="TFS test rules"))
        mock(patch.object(llm, "load_prompt", return_value="TFS test task"))
        self.cli = mock(patch.object(subprocess, "run"))
        self.ask = mock(patch.object(llm, "ask"))
        self.client = mock(patch.object(llm, "client", side_effect=AssertionError("paid retry")))
        self.set_result({"is_error": True, "result": CAP})

    def set_result(self, obj, code=0):
        self.cli.return_value = subprocess.CompletedProcess([], code, json.dumps(obj), "unrelated warning")

    def test_normal_claude_keeps_schema_and_secrets_private(self):
        self.set_result({"is_error": False, "structured_output": {"count": 3}})
        self.assertEqual(llm.structured("title_writer", "fixture", Record).count, 3)
        self.ask.assert_not_called()
        self.assertIn("--json-schema", self.cli.call_args.args[0])
        env = self.cli.call_args.kwargs["env"]
        self.assertIn("CLAUDE_CODE_OAUTH_TOKEN", env)
        for key in ["SUBSCRIPTION_DISPATCH_TOKEN", "RELAY_SOURCE_TOKEN", "ANTHROPIC_API_KEY",
                    "YOUTUBE_CLIENT_SECRET"]:
            self.assertNotIn(key, env)

    def test_normal_errors_do_not_route(self):
        for message in ["rate_limit", "bad login", "context limit reached", "output size limit exceeded"]:
            self.set_result({"is_error": True, "result": message}, 1)
            with self.assertRaises(RuntimeError):
                llm.structured("title_writer", "fixture", Record)
        self.ask.assert_not_called()

    def test_missing_credential_or_untrusted_repo_preserves_quota_pause(self):
        for override in [{"SUBSCRIPTION_DISPATCH_TOKEN": ""}, {"GITHUB_REF": "refs/heads/other"},
                         {"GITHUB_REPOSITORY": "other/repo"}]:
            with patch.dict(os.environ, override), self.assertRaises(llm.UsageLimitError):
                llm.structured("title_writer", "fixture", Record)
        self.ask.assert_not_called()
        self.client.assert_not_called()

    def test_sample_format_on_branch_may_use_relay(self):
        self.ask.side_effect = ['{"count":2}', PASS]
        with patch.dict(os.environ, {"GITHUB_REF": "refs/heads/claude/mixed-format",
                                     "TFS_COMMAND": "sample --kind vertical",
                                     "TFS_SAMPLE_FORMAT": "mixed"}):
            self.assertEqual(llm.structured("title_writer", "fixture", Record).count, 2)
        self.assertEqual(self.ask.call_count, 2)

    def test_city_revision_reviews_only_latest_candidate(self):
        self.ask.side_effect = ['{"count":1}', FIX, '{"count":2}', PASS]
        task = json.dumps({"your_last_plan": ["obsolete label"], "dossier": "support"})
        self.assertEqual(llm.structured("city_designer", task, Record).count, 2)
        self.assertIn("obsolete label", self.ask.call_args_list[0].args[0])
        for n in [1, 3]:
            review = self.ask.call_args_list[n].args[0]
            self.assertNotIn("obsolete label", review)
            self.assertIn("support", review)
        obj = json.loads(review.splitlines()[-1])
        self.assertEqual(obj["feedback"], "fix the count")
        self.assertEqual(json.loads(obj["answer"]), {"count": 2})

    def test_independent_schema_review(self):
        self.ask.side_effect = ['{"count":2}', PASS]
        self.assertEqual(llm.structured("title_writer", "fixture", Record).count, 2)
        self.assertEqual(self.ask.call_count, 2)
        self.assertTrue(all(not c.kwargs["search"] for c in self.ask.call_args_list))
        self.assertIn("TFS test rules", self.ask.call_args_list[0].args[0])
        self.assertIn("TFS test task", self.ask.call_args_list[1].args[0])

    def test_review_approval_allows_extra_notes(self):
        self.ask.side_effect = ['{"count":2}', '{"approved":true,"notes":"ok"}']
        self.assertEqual(llm.structured("title_writer", "fixture", Record).count, 2)

    def test_research_url_revision_keeps_review_slot(self):
        self.ask.side_effect = ["no urls yet", "fixture https://example.org/item", FIX,
                                "revised https://example.org/item", PASS]
        self.assertIn("https://example.org/item", llm.research("researcher", "fixture", 3))
        self.assertEqual([c.kwargs["search"] for c in self.ask.call_args_list],
                         [True, True, True, True, True])
        self.assertTrue(all(c.kwargs["search"] for c in self.ask.call_args_list))
        self.assertIn("Scoped TFS re-review", self.ask.call_args_list[4].args[0])

    def test_research_scoped_rereview_after_first_reject(self):
        self.ask.side_effect = [
            "dossier https://example.org/irr",
            '{"approved":false,"correction":"Quote Rule IV Sec 8\\nFix NZ compare\\nKeep Sources"}',
            "fixed dossier https://example.org/irr",
            PASS,
        ]
        out = llm.research("researcher", "fixture", 3)
        self.assertIn("https://example.org/irr", out)
        self.assertIn("Scoped TFS re-review", self.ask.call_args_list[3].args[0])
        self.assertIn("at most 3 short bullets", self.ask.call_args_list[1].args[0])

    def test_schema_scoped_rereview_after_first_reject(self):
        self.ask.side_effect = ['{"count":1}', FIX, '{"count":2}', PASS]
        self.assertEqual(llm.structured("mixed_designer", "fixture", Record).count, 2)
        self.assertIn("Scoped TFS re-review", self.ask.call_args_list[3].args[0])
        self.assertNotIn("new nits", self.ask.call_args_list[1].args[0])

    def test_research_ceiling_accepts_primary_ph_sources(self):
        dossier = "## The rule\nQuote.\n## Sources\n[S1] https://www.dole.gov.ph/irr"
        reject = '{"approved":false,"correction":"still incomplete"}'
        self.ask.side_effect = [dossier, reject, dossier, reject, dossier, reject]
        out = llm.research("researcher", "fixture", 3)
        self.assertIn("dole.gov.ph", out)
        self.assertEqual(self.ask.call_count, 6)

    def test_schema_trailing_text_and_parse_revision(self):
        self.ask.side_effect = ['{"count":1}\nThanks.', PASS]
        self.assertEqual(llm.structured("title_writer", "fixture", Record).count, 1)
        self.ask.reset_mock()
        self.ask.side_effect = ["not json", '{"count":2}', PASS]
        self.assertEqual(llm.structured("title_writer", "fixture", Record).count, 2)
        self.assertIn("only one JSON object", self.ask.call_args_list[1].args[0])

    def test_one_revision_and_fresh_review(self):
        self.ask.side_effect = ['{"count":2}', FIX, '{"count":3}', PASS]
        self.assertEqual(llm.structured("title_writer", "fixture", Record).count, 3)
        self.assertIn("fix the count", self.ask.call_args_list[-2].args[0])
        # Second review is scoped: it may repeat the prior feedback, but must not open a fresh full review.
        self.assertIn("Scoped TFS re-review", self.ask.call_args_list[-1].args[0])
        self.assertEqual(self.ask.call_count, 4)

    def test_bad_schema_reviewer_and_outage_fail_closed(self):
        for replies in [['{}', '{}', '{}'], ['{"count":1}', 'not a review'], ['{"count":1}', '{"approved":1}'],
                        ['{"count":1}', FIX, '{"count":2}', FIX, '{"count":3}', FIX],
                        [RuntimeError("relay unavailable")]]:
            self.ask.side_effect = replies
            with self.assertRaises(llm.UsageLimitError):
                llm.structured("title_writer", "fixture", Record)
        self.client.assert_not_called()

    def test_web_only_for_research(self):
        self.ask.side_effect = ["fixture https://example.org/item", PASS]
        llm.research("researcher", "fixture", 3)
        # Research answer and its independent review both get live search (Codex web_search).
        self.assertEqual([c.kwargs["search"] for c in self.ask.call_args_list], [True, True])
        self.assertIn("up to 3 searches", self.ask.call_args_list[0].args[0])
        self.ask.side_effect = ["no sources", "still no sources"]
        with self.assertRaises(llm.UsageLimitError):
            llm.research("researcher", "fixture")
        self.ask.side_effect = [RuntimeError("no search evidence")]
        with self.assertRaises(llm.UsageLimitError):
            llm.research("researcher", "fixture")

    def test_images_follow_both_review_calls(self):
        self.ask.side_effect = ['{"count":1}', PASS]
        with patch.object(Path, "resolve", return_value=Path("fixture.png")), patch.object(Path, "is_file", return_value=True):
            out = llm.structured_with_images("visual_qa", "fixture", ["fixture.png"], Record)
        self.assertEqual(out.count, 1)
        self.assertEqual([c.kwargs["images"] for c in self.ask.call_args_list], [("fixture.png",), ("fixture.png",)])
        self.assertTrue(all(not c.kwargs["search"] for c in self.ask.call_args_list))

    def test_pauses_and_workflow(self):
        workflow = (ROOT / ".github/workflows/_run.yml").read_text(encoding="utf8")
        cfg = yaml.safe_load(workflow)
        step, = [s for s in cfg["jobs"]["run"]["steps"] if s.get("run") == "python -m tfs.cli $TFS_COMMAND"]
        for name in ["SUBSCRIPTION_DISPATCH_TOKEN", "RELAY_SOURCE_TOKEN"]:
            self.assertIn("refs/heads/main", step["env"][name])
            self.assertIn("github.repository ==", step["env"][name])
            self.assertIn("inputs.needs_claude", step["env"][name])
            self.assertNotIn("verify", step["env"][name])
        self.assertNotIn("CODEX_AUTH", workflow)
        self.assertNotIn("ANTHROPIC_API_KEY", workflow)
        smoke = (ROOT / ".github/workflows/subscription-smoke.yml").read_text(encoding="utf8")
        self.assertEqual(yaml.safe_load(smoke)["permissions"], {"contents": "read"})
        for no in ["python -m tfs.cli", "RELAY_SOURCE_TOKEN", "YOUTUBE_", "TELEGRAM_", "META_PAGE_"]:
            self.assertNotIn(no, smoke)


if __name__ == "__main__":
    unittest.main()
