#!/usr/bin/env python3
"""Wait for this run's SonarCloud analysis and approve only its exact PR commit."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


SONAR_HOST = "sonarcloud.io"
CE_TASK_PATH = "/api/ce/task"
RETRYABLE_HTTP_CODES = {404, 408, 425, 429, 500, 502, 503, 504}


def validate_ce_task_url(url: str) -> None:
    """Reject unexpected destinations before sending the Sonar token."""
    parsed = urllib.parse.urlparse(url)
    if (
        parsed.scheme != "https"
        or parsed.hostname != SONAR_HOST
        or parsed.port not in (None, 443)
        or parsed.path != CE_TASK_PATH
    ):
        raise ValueError("CE_TASK_URL must be an HTTPS SonarCloud compute-task URL")


def get_json(url: str, token: str) -> dict:
    request = urllib.request.Request(
        url,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


def get_json_with_retry(
    url: str,
    token: str,
    *,
    attempts: int,
    delay_seconds: int = 5,
    retry_404: bool = False,
) -> dict:
    """Retry only transient network/server responses; fail fast on auth/client errors."""
    for attempt in range(1, attempts + 1):
        try:
            return get_json(url, token)
        except urllib.error.HTTPError as exc:
            retryable = exc.code in RETRYABLE_HTTP_CODES
            if exc.code == 404 and not retry_404:
                retryable = False
            if not retryable or attempt == attempts:
                raise
            print(f"[attempt {attempt}] Transient SonarCloud HTTP {exc.code}; retrying")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if attempt == attempts:
                raise
            print(f"[attempt {attempt}] Transient SonarCloud connection error: {exc}")
        if attempt < attempts:
            time.sleep(delay_seconds)
    raise RuntimeError("SonarCloud request exhausted its retry budget")


def wait_for_analysis(ce_task_url: str, token: str, *, attempts: int = 30) -> str:
    last_status = None
    for attempt in range(1, attempts + 1):
        try:
            task = get_json_with_retry(
                ce_task_url,
                token,
                attempts=1,
                retry_404=True,
            ).get("task", {})
            last_status = task.get("status")
            if last_status == "SUCCESS":
                analysis_id = task.get("analysisId")
                if analysis_id:
                    return analysis_id
                raise RuntimeError("SonarCloud task succeeded without an analysisId")
            if last_status in {"FAILED", "CANCELED"}:
                raise RuntimeError(
                    f"SonarCloud compute task ended with {last_status}: "
                    f"{task.get('errorMessage', 'no error message')}"
                )
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as exc:
            if attempt == attempts:
                raise RuntimeError(
                    f"Unable to retrieve SonarCloud compute task after {attempts} attempts"
                ) from exc
            print(f"[attempt {attempt}] Waiting for SonarCloud compute task: {exc}")
        if attempt < attempts:
            time.sleep(5)
    raise RuntimeError(
        f"Timed out waiting for SonarCloud compute task (last status: {last_status})"
    )


def post_comment(pr: str, repo: str, message: str) -> None:
    subprocess.run(
        ["gh", "pr", "review", pr, "-R", repo, "--comment", "--body", message],
        check=False,
    )


def approve_commit(pr: str, repo: str, head_sha: str, message: str) -> None:
    result = subprocess.run(
        [
            "gh", "api", "-X", "POST", f"repos/{repo}/pulls/{pr}/reviews",
            "-f", "event=APPROVE",
            "-f", f"commit_id={head_sha}",
            "-f", f"body={message}",
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"GitHub approval failed: {result.stderr.strip()}")


def main() -> int:
    ce_task_url = (os.environ.get("CE_TASK_URL") or "").strip()
    project = (os.environ.get("SONAR_PROJECT") or "").strip()
    token = (os.environ.get("SONAR_TOKEN") or "").strip()
    pr = (os.environ.get("PR_NUMBER") or "").strip()
    repo = (os.environ.get("REPO") or "").strip()
    head_sha = (os.environ.get("HEAD_SHA") or "").strip()
    dashboard = f"https://sonarcloud.io/dashboard?id={project}&pullRequest={pr}"

    try:
        validate_ce_task_url(ce_task_url)
        if not project or not token or not pr.isdigit():
            raise ValueError("SONAR_PROJECT, SONAR_TOKEN and a numeric PR_NUMBER are required")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
            raise ValueError("REPO must be in owner/name format")
        if not re.fullmatch(r"[0-9a-fA-F]{40}", head_sha):
            raise ValueError("HEAD_SHA must be the exact 40-character PR head commit SHA")

        analysis_id = wait_for_analysis(ce_task_url, token)
        qg_url = (
            "https://sonarcloud.io/api/qualitygates/project_status"
            f"?analysisId={urllib.parse.quote(analysis_id, safe='')}"
        )
        quality_gate = get_json_with_retry(qg_url, token, attempts=5)
        status = quality_gate.get("projectStatus", {}).get("status")
        print(
            f"SonarCloud Quality Gate for {project} PR #{pr} "
            f"(analysisId={analysis_id}): {status}"
        )

        if status != "OK":
            message = (
                f"SonarCloud Quality Gate status is **{status or 'MISSING'}** "
                f"for analysis `{analysis_id}`. Approval blocked: {dashboard}"
            )
            post_comment(pr, repo, message)
            return 1

        message = (
            f"SonarCloud Quality Gate **PASSED (OK)** for PR #{pr} "
            f"(analysis `{analysis_id}`, commit `{head_sha}`). Dashboard: {dashboard}"
        )
        approve_commit(pr, repo, head_sha, message)
        print(f"PR #{pr} approved for analyzed commit {head_sha}.")
        return 0
    except Exception as exc:
        print(f"SonarCloud gate failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
