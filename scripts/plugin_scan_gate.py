#!/usr/bin/env python3
"""Decide the plugin-scanner job from the scanner's own report.

    scripts/plugin_scan_gate.py plugin-scan.json [--root .] [--reviewed .github/plugin-scan-reviewed.json]

Why this exists
---------------
The scanner calls any `token = "..."` a hardcoded secret. In this repository
that field mostly holds an emem citation token: a public name such as
`emem:fact:<cell>:<cid>`, meant to be printed. The scanner has no way to say
so, and its own ways to be quieter are too wide: a baseline drops a whole rule,
and an ignored path drops everything in the file.

It also reports only the FIRST match of a file. A list of accepted lines would
therefore let a real key further down pass unseen. So for each file it flags,
this script reads every match again, and each one must be accounted for:

  HARDCODED_SECRET             the value is a public emem token, or exactly this
                               value in this file was reviewed
  DANGEROUS_DYNAMIC_EXECUTION  each line that evaluates code was reviewed, word
                               for word

Any other finding of high or critical severity fails, as before. So does a
missing report, and a report that says the scan did not finish.

It does not look at files that the scanner did not flag. It is no secret
scanner of its own. Values are never printed, only file, line and field.
"""
import argparse
import json
import pathlib
import re
import sys

# The scanner's generic patterns in one, with the field name kept.
NAMED = re.compile(
    r"(?P<name>password|secret|token|api_?key|private_key)\s*[=:]\s*[\"'](?P<value>[^\s\"']{8,})", re.I)
# Keys that are known by their own shape, whatever field they stand in.
SHAPED = re.compile(
    r"AKIA[0-9A-Z]{16}"
    r"|aws_secret_access_key\s*[=:]\s*[\"']?[A-Za-z0-9/+=]{40}"
    r"|gh[pous]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9\-]{20}"
    r"|xox[bpasre]-[A-Za-z0-9\-]{10,}|xapp-[A-Za-z0-9\-]{10,}"
    r"|(?<![A-Za-z0-9])sk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}"
    r"|-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----", re.I)
PUBLIC = re.compile(r"emem:(?:fact|cell|tree|raster|cube|rasterset|derived|own):[A-Za-z0-9._:#=,\-]*")
EVALUATES = re.compile(r"new\s+Function\s*\(|\beval\s*(?:\?\.)?\s*\(")


def line_of(text, offset):
    return text.count("\n", 0, offset) + 1


def secret_problems(name, text, first_line, reviewed):
    """Every match in the file that nobody accounted for."""
    known = {r["value"] for r in reviewed.get("values", []) if r["file"] == name}
    out, seen = [], set()
    for m in NAMED.finditer(text):
        seen.add(line_of(text, m.start()))
        value = m["value"]
        if not PUBLIC.fullmatch(value) and value not in known:
            out.append((line_of(text, m.start()), f"a value in the field `{m['name']}` that is not a public emem token"))
    for m in SHAPED.finditer(text):
        seen.add(line_of(text, m.start()))
        out.append((line_of(text, m.start()), "the shape of a real key"))
    if first_line not in seen:
        # The scanner knows a pattern that this script does not.
        out.append((first_line, "a match that this check cannot explain"))
    return out


def code_problems(name, text, reviewed):
    known = {r["line"] for r in reviewed.get("evaluates", []) if r["file"] == name}
    lines = [(n, l.strip()) for n, l in enumerate(text.split("\n"), 1) if EVALUATES.search(l)]
    if not lines:
        return [(None, "evaluated code that this check cannot find")]
    return [(n, "a line that evaluates code and was not reviewed") for n, l in lines if l not in known]


def problems(report, root, reviewed):
    findings = report.get("findings")
    if not isinstance(findings, list):
        return [("", None, "the report has no list of findings")]
    out = []
    for f in findings:
        rule, name, line = f.get("ruleId"), f.get("filePath") or "", f.get("lineNumber")
        if rule == "SCAN_RESOURCE_BUDGET_EXCEEDED":
            out.append((name, line, "the scan did not finish, so it says nothing about the rest"))
            continue
        if str(f.get("severity", "")).lower() not in ("high", "critical"):
            continue
        if rule not in ("HARDCODED_SECRET", "DANGEROUS_DYNAMIC_EXECUTION"):
            out.append((name, line, f"{rule}: {f.get('title', '')}"))
            continue
        try:
            text = (root / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            out.append((name, line, f"{rule}, and the file cannot be read"))
            continue
        found = (secret_problems(name, text, line, reviewed) if rule == "HARDCODED_SECRET"
                 else code_problems(name, text, reviewed))
        out += [(name, n, why) for n, why in found]
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("report")
    ap.add_argument("--root", default=".")
    ap.add_argument("--reviewed", default=".github/plugin-scan-reviewed.json")
    a = ap.parse_args()
    root = pathlib.Path(a.root)
    try:
        report = json.loads(pathlib.Path(a.report).read_text(encoding="utf-8"))
        reviewed = json.loads((root / a.reviewed).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"::error title=plugin scan gate::no report to decide from ({e})")
        return 1
    bad = problems(report, root, reviewed)
    for name, line, why in bad:
        where = f"file={name},line={line}," if name and line else f"file={name}," if name else ""
        print(f"::error {where}title=plugin scan gate::{name}{':' + str(line) if line else ''} {why}")
    high = sum(str(f.get("severity", "")).lower() in ("high", "critical") for f in report.get("findings") or [])
    print(f"plugin scan gate: {high} high findings read again, {len(bad)} not accounted for")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
