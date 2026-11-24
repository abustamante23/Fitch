"""Summarize a pytest JUnit XML report into the GitHub Actions job summary.

    python junit_summary.py REPORT.xml "Title" [--require-tests N] [--forbid-skips]

Prints passed/failed/errors/skipped counts, lists failures and skip reasons, and exits non-zero
if --require-tests or --forbid-skips are not met.
"""
import argparse
import os
import sys
import xml.etree.ElementTree as ET


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("report")
    parser.add_argument("title")
    parser.add_argument("--require-tests", type=int)
    parser.add_argument("--forbid-skips", action="store_true")
    args = parser.parse_args()

    root = ET.parse(args.report).getroot()
    cases = list(root.iter("testcase"))
    failed, errors, skipped = [], [], []
    for case in cases:
        name = f"{case.get('classname')}::{case.get('name')}"
        if case.find("failure") is not None:
            failed.append(name)
        elif case.find("error") is not None:
            errors.append(name)
        elif case.find("skipped") is not None:
            skipped.append(f"{name} ({case.find('skipped').get('message', '')})")
    passed = len(cases) - len(failed) - len(errors) - len(skipped)

    lines = [
        f"### {args.title}",
        "",
        "| Total | Passed | Failed | Errors | Skipped |",
        "| --- | --- | --- | --- | --- |",
        f"| {len(cases)} | {passed} | {len(failed)} | {len(errors)} | {len(skipped)} |",
        "",
    ]
    for label, names in (("Failed", failed), ("Errors", errors), ("Skipped", skipped)):
        if names:
            lines.append(f"**{label}:**")
            lines.extend(f"- `{name}`" for name in names)
            lines.append("")

    problems = []
    if args.require_tests is not None and len(cases) != args.require_tests:
        problems.append(f"expected exactly {args.require_tests} tests, found {len(cases)}")
    if args.forbid_skips and skipped:
        problems.append(f"{len(skipped)} test(s) were skipped, but none may be")
    lines.extend(f"**Check failed:** {problem}" for problem in problems)

    text = "\n".join(lines) + "\n"
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(text)
    return 1 if problems or failed or errors else 0


if __name__ == "__main__":
    sys.exit(main())
