import json, os, subprocess, sys, time, urllib.request, urllib.error

ce_url = (os.environ.get("CE_TASK_URL") or "").strip()
project = os.environ["SONAR_PROJECT"]
token = os.environ.get("SONAR_TOKEN", "")
pr = os.environ["PR_NUMBER"]
repo = os.environ["REPO"]
dashboard = f"https://sonarcloud.io/dashboard?id={project}&pullRequest={pr}"

if not ce_url.startswith("https://sonarcloud.io/api/ce/task"):
    print(f"Missing or unexpected CE task URL for PR #{pr}: {ce_url!r}")
    sys.exit(1)

def get_json(url):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))

analysis_id = None
task_status = None
for attempt in range(1, 31):
    try:
        task = get_json(ce_url).get("task", {})
        task_status = task.get("status")
        if task_status == "SUCCESS":
            analysis_id = task.get("analysisId")
            break
        if task_status in ("FAILED", "CANCELED"):
            print(f"SonarCloud compute task ended with {task_status}: {task.get('errorMessage')}")
            sys.exit(1)
    except Exception as exc:
        print(f"[attempt {attempt}] Error polling CE task: {exc}")
    time.sleep(5)

if not analysis_id:
    print(f"Timed out waiting for SonarCloud CE task (last status: {task_status}).")
    sys.exit(1)

qg_url = f"https://sonarcloud.io/api/qualitygates/project_status?analysisId={analysis_id}"
status = None
for attempt in range(1, 6):
    try:
        status = get_json(qg_url).get("projectStatus", {}).get("status")
        break
    except Exception as exc:
        print(f"[attempt {attempt}] Error reading Quality Gate: {exc}")
        time.sleep(5)
print(f"SonarCloud Quality Gate for {project} PR #{pr} (analysisId={analysis_id}): {status}")
if status != "OK":
    msg = (
        f"SonarCloud Quality Gate status is **{status or 'MISSING'}** for analysis `{analysis_id}`. "
        f"Auto-approval blocked until Quality Gate passes: {dashboard}"
    )
    subprocess.run(
        ["gh", "pr", "review", pr, "-R", repo, "--comment", "--body", msg],
        check=False,
    )
    sys.exit(1)

msg = f"SonarCloud Quality Gate **PASSED (OK)** for PR #{pr} (analysis `{analysis_id}`). Dashboard: {dashboard}"
# Pin the approval to the analyzed commit, so a newer push is never approved by this run.
head_sha = os.environ["HEAD_SHA"]
res = subprocess.run(
    ["gh", "api", "-X", "POST", f"repos/{repo}/pulls/{pr}/reviews",
     "-f", "event=APPROVE", "-f", f"commit_id={head_sha}", "-f", f"body={msg}"],
    capture_output=True,
    text=True,
)
if res.returncode != 0:
    print("Auto-approve failed:", res.stderr.strip())
    sys.exit(1)
print("PR approved by SonarCloud Gate Bot.")
