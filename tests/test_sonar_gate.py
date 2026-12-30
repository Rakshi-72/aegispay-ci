import importlib.util
import os
import pathlib
import subprocess
import unittest
import urllib.error
from unittest import mock


SCRIPT = pathlib.Path(__file__).parents[1] / "actions" / "sonar-gate" / "sonar_gate.py"
SPEC = importlib.util.spec_from_file_location("sonar_gate", SCRIPT)
sonar_gate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sonar_gate)


class SonarGateTests(unittest.TestCase):
    def test_ce_url_requires_exact_sonarqube_host_and_path(self):
        sonar_gate.validate_ce_task_url("https://sonarcloud.io/api/ce/task?id=abc")
        for bad_url in (
            "http://sonarcloud.io/api/ce/task?id=abc",
            "https://sonarcloud.io.evil.example/api/ce/task?id=abc",
            "https://sonarcloud.io/api/ce/task-evil?id=abc",
            "https://example.com/api/ce/task?id=abc",
        ):
            with self.subTest(url=bad_url):
                with self.assertRaises(ValueError):
                    sonar_gate.validate_ce_task_url(bad_url)

    @mock.patch.object(sonar_gate.time, "sleep")
    @mock.patch.object(sonar_gate, "get_json")
    def test_quality_gate_retries_transient_503_then_returns_ok(self, get_json, _sleep):
        error = urllib.error.HTTPError(
            "https://sonarcloud.io/api/qualitygates/project_status",
            503,
            "temporarily unavailable",
            hdrs=None,
            fp=None,
        )
        get_json.side_effect = [error, {"projectStatus": {"status": "OK"}}]
        result = sonar_gate.get_json_with_retry(
            "https://sonarcloud.io/api/qualitygates/project_status",
            "token",
            attempts=5,
        )
        self.assertEqual(result["projectStatus"]["status"], "OK")
        self.assertEqual(get_json.call_count, 2)

    @mock.patch.object(sonar_gate.time, "sleep")
    @mock.patch.object(sonar_gate, "get_json")
    def test_wait_for_analysis_waits_until_task_succeeds(self, get_json, _sleep):
        get_json.side_effect = [
            {"task": {"status": "PENDING"}},
            {"task": {"status": "SUCCESS", "analysisId": "analysis-123"}},
        ]
        result = sonar_gate.wait_for_analysis(
            "https://sonarcloud.io/api/ce/task?id=task-123",
            "token",
            attempts=3,
        )
        self.assertEqual(result, "analysis-123")

    @mock.patch.dict(
        os.environ,
        {
            "CE_TASK_URL": "https://sonarcloud.io/api/ce/task?id=task",
            "SONAR_PROJECT": "owner_project",
            "SONAR_TOKEN": "token",
            "PR_NUMBER": "42",
            "REPO": "owner/repo",
            "HEAD_SHA": "a" * 40,
        },
        clear=True,
    )
    @mock.patch.object(sonar_gate, "wait_for_analysis", return_value="analysis-123")
    @mock.patch.object(
        sonar_gate,
        "get_json_with_retry",
        return_value={"projectStatus": {"status": "ERROR"}},
    )
    @mock.patch.object(sonar_gate, "post_comment")
    @mock.patch.object(sonar_gate, "approve_commit")
    def test_failed_gate_comments_but_never_approves(
        self, approve_commit, post_comment, _quality_gate, _wait
    ):
        self.assertEqual(sonar_gate.main(), 1)
        post_comment.assert_called_once()
        approve_commit.assert_not_called()

    @mock.patch.dict(
        os.environ,
        {
            "CE_TASK_URL": "https://sonarcloud.io/api/ce/task?id=task",
            "SONAR_PROJECT": "owner_project",
            "SONAR_TOKEN": "token",
            "PR_NUMBER": "42",
            "REPO": "owner/repo",
            "HEAD_SHA": "b" * 40,
        },
        clear=True,
    )
    @mock.patch.object(sonar_gate, "wait_for_analysis", return_value="analysis-123")
    @mock.patch.object(
        sonar_gate,
        "get_json_with_retry",
        return_value={"projectStatus": {"status": "OK"}},
    )
    @mock.patch.object(sonar_gate, "approve_commit")
    def test_passed_gate_approves_exact_analyzed_pr_head(
        self, approve_commit, _quality_gate, _wait
    ):
        self.assertEqual(sonar_gate.main(), 0)
        approve_commit.assert_called_once()
        args = approve_commit.call_args.args
        self.assertEqual(args[0], "42")
        self.assertEqual(args[1], "owner/repo")
        self.assertEqual(args[2], "b" * 40)

    @mock.patch.dict(
        os.environ,
        {
            "CE_TASK_URL": "https://sonarcloud.io.evil.example/api/ce/task?id=task",
            "SONAR_PROJECT": "owner_project",
            "SONAR_TOKEN": "token",
            "PR_NUMBER": "42",
            "REPO": "owner/repo",
            "HEAD_SHA": "c" * 40,
        },
        clear=True,
    )
    @mock.patch.object(sonar_gate, "wait_for_analysis")
    def test_invalid_ce_url_fails_before_sending_token(self, wait_for_analysis):
        self.assertEqual(sonar_gate.main(), 1)
        wait_for_analysis.assert_not_called()


if __name__ == "__main__":
    unittest.main()
