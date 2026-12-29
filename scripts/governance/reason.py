"""One line saying why a CI job failed, shown in the report under "What we found".

Usage: reason.py <build|unit-tests|lint|dependency-scan|secret-scan|sonar>
The text is for display only; the job result alone decides the gate. It never includes a secret value.
"""
import base64
import json
import os
import pathlib
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

WORKSPACE = os.environ.get("GITHUB_WORKSPACE", os.getcwd())
TEMP = pathlib.Path(os.environ.get("RUNNER_TEMP", "."))


def relative(path):
    return os.path.relpath(path, WORKSPACE) if os.path.isabs(path) else path


def summary(items, shown=2):
    items = list(dict.fromkeys(" ".join(i.split())[:120] for i in items))
    more = f"; +{len(items) - shown} more" if len(items) > shown else ""
    return "; ".join(items[:shown]) + more


def compile_errors(log):
    found = re.findall(r"(?m)^\[ERROR\] (\S+\.java):\[(\d+),\d+\] (.+)$", log)
    if found:
        return summary(f"{relative(p)} line {n}: {m}" for p, n, m in found)
    first = re.search(r"(?m)^\[ERROR\] (.+)$", log)
    return summary([first.group(1)]) if first else ""


def failed_tests(root):
    out = []
    for report in sorted(pathlib.Path(root).glob("**/target/*-reports/TEST-*.xml")):
        for case in ET.parse(report).getroot().iter("testcase"):
            problem = next((c for c in case if c.tag in ("failure", "error")), None)
            if problem is not None:
                name = f"{case.get('classname', '').split('.')[-1]}.{case.get('name', '')}"
                out.append(f"{name}: {problem.get('message') or problem.get('type') or 'failed'}")
    return summary(out)


def lint_findings(log):
    found = re.findall(r"(?m)^\[(?:ERROR|WARN)\]\s+(.+?):(\d+)(?::\d+)?: (.*)$", log)
    return summary(f"{relative(p)} line {n}: {m}" for p, n, m in found)


def vulnerabilities(data):
    out = []
    for result in data.get("results") or []:
        for item in result.get("packages") or []:
            package = item.get("package", {})
            ids = [i for group in item.get("groups") or [] for i in group.get("ids", [])]
            if ids:
                extra = f" and {len(ids) - 1} more" if len(ids) > 1 else ""
                out.append(f"{package.get('name')} {package.get('version')}: {ids[0]}{extra}")
    return summary(out)


def secrets_found(data):
    # Only where and what kind. The matched text is deliberately never read.
    return summary(f"{f.get('File')} line {f.get('StartLine')}: {f.get('RuleID')}" for f in data or [])


def quality_gate(data):
    failed = [c for c in data.get("projectStatus", {}).get("conditions", []) if c.get("status") == "ERROR"]
    return summary((f"{c.get('metricKey', '').replace('_', ' ')} is {c.get('actualValue')} "
                    f"(limit {c.get('errorThreshold')})" for c in failed), shown=4)


def read(name):
    path = TEMP / name
    return path.read_text(errors="replace") if path.is_file() else ""


def reason(kind):
    if kind == "build":
        return compile_errors(read("mvn.log"))
    if kind == "unit-tests":
        return failed_tests(WORKSPACE) or compile_errors(read("mvn.log"))
    if kind == "lint":
        return lint_findings(read("lint.log"))
    if kind == "dependency-scan":
        if not read("osv.json"):
            return "The project did not build, so nothing was scanned"
        return vulnerabilities(json.loads(read("osv.json")))
    if kind == "secret-scan":
        return secrets_found(json.loads(read("gitleaks.json") or "[]"))
    if kind == "sonar":
        query = urllib.parse.urlencode({"projectKey": os.environ["SONAR_PROJECT_KEY"],
                                        "pullRequest": os.environ.get("PR_NUMBER", "")} if os.environ.get("PR_NUMBER")
                                       else {"projectKey": os.environ["SONAR_PROJECT_KEY"]})
        url = f"{os.environ['SONAR_HOST_URL'].rstrip('/')}/api/qualitygates/project_status?{query}"
        request = urllib.request.Request(url)
        if os.environ.get("SONAR_TOKEN"):
            key = base64.b64encode(f"{os.environ['SONAR_TOKEN']}:".encode()).decode()
            request.add_header("Authorization", f"Basic {key}")
        with urllib.request.urlopen(request, timeout=30) as response:
            return quality_gate(json.load(response))
    return ""


def main():
    try:
        text = reason(sys.argv[1])
    except Exception as e:    # a missing reason must never hide the failure itself
        print(f"No reason available: {e}")
        return
    print(f"Reason: {text}".replace("::", ": :"))
    with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a") as f:
        f.write(f"reason={text}\n")


if __name__ == "__main__":
    main()
