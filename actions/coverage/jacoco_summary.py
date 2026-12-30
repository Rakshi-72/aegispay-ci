import json, os, subprocess, xml.etree.ElementTree as ET
from pathlib import Path

reports = sorted(
    p for p in Path(".").rglob("jacoco.xml")
    if "_sdk" not in p.parts and ".git" not in p.parts and p.parent.name == "jacoco"
)
if not reports:
    print("No JaCoCo XML reports found.")
    raise SystemExit(0)

def pct(covered, missed):
    total = covered + missed
    return f"{(covered / total * 100):.1f}% ({covered}/{total})" if total else "N/A"

rows = []
totals = {"LINE": [0, 0], "BRANCH": [0, 0], "INSTRUCTION": [0, 0]}
for rpt in reports:
    root = ET.parse(rpt).getroot()
    mod = rpt.parents[3].as_posix()
    if mod == ".":
        mod = root.attrib.get("name", "root")
    stats = {"LINE": [0, 0], "BRANCH": [0, 0], "INSTRUCTION": [0, 0]}
    for c in root.findall("counter"):
        t = c.attrib.get("type")
        if t in stats:
            cov = int(c.attrib.get("covered", 0))
            mis = int(c.attrib.get("missed", 0))
            stats[t] = [cov, mis]
            totals[t][0] += cov
            totals[t][1] += mis
    rows.append(
        f"| `{mod}` | {pct(*stats['LINE'])} | {pct(*stats['BRANCH'])} | {pct(*stats['INSTRUCTION'])} |"
    )

total_row = (
    f"| **Total** | **{pct(*totals['LINE'])}** | **{pct(*totals['BRANCH'])}** | **{pct(*totals['INSTRUCTION'])}** |"
)
md = "\n".join([
    "<!-- aegispay-jacoco-coverage -->",
    "### JaCoCo Code Coverage",
    "",
    "| Module | Line | Branch | Instruction |",
    "|---|---|---|---|",
    *rows,
    total_row,
    "",
    "_Generated directly from `target/site/jacoco/jacoco.xml` during Maven `verify`. (SonarCloud Automatic Analysis does not ingest JaCoCo XML unless switched to CI-based `sonar:sonar` with `SONAR_TOKEN`.)_",
])

summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
if summary_path:
    with open(summary_path, "a", encoding="utf-8") as fh:
        fh.write(md + "\n")
print(md)

if os.environ.get("SAME_REPO_PR") == "true" and os.environ.get("PR_NUMBER"):
    repo = os.environ["REPO"]
    pr = os.environ["PR_NUMBER"]
    marker = "<!-- aegispay-jacoco-coverage -->"
    existing = subprocess.run(
        ["gh", "api", f"repos/{repo}/issues/{pr}/comments", "--paginate"],
        capture_output=True, text=True, check=False,
    )
    comment_id = None
    if existing.returncode == 0 and existing.stdout.strip():
        for item in json.loads(existing.stdout):
            if marker in (item.get("body") or ""):
                comment_id = item.get("id")
                break
    if comment_id:
        subprocess.run(
            ["gh", "api", "-X", "PATCH", f"repos/{repo}/issues/comments/{comment_id}", "-f", f"body={md}"],
            check=True,
        )
        print(f"Updated sticky coverage comment #{comment_id}")
    else:
        subprocess.run(
            ["gh", "api", "-X", "POST", f"repos/{repo}/issues/{pr}/comments", "-f", f"body={md}"],
            check=True,
        )
        print("Posted new coverage comment.")
