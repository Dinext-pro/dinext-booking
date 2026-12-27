"""Project executable acceptance evidence onto the approved scenario list."""

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent.parent
CASE_ID = re.compile(r"(?<![A-Z0-9])([A-Z][A-Z0-9]{1,5})[-_](\d{2})(?![0-9])")
LABELS = {"passed": "Пройден", "failed": "Ошибка", "skipped": "Пропущен", "missing": "Нет прогона"}


def cases_for(name):
    return {f"{prefix}-{number}" for prefix, number in CASE_ID.findall(name)}


def read_evidence(directory, malformed, failed_tests):
    for path in sorted(directory.glob("*.xml")):
        try:
            tree = ElementTree.parse(path)
        except ElementTree.ParseError as error:
            malformed.append(f"{path}: {error}")
            continue
        for case in tree.iter("testcase"):
            location = case.get("classname", "")
            name = case.get("name", "")
            status = "passed"
            if case.find("error") is not None or case.find("failure") is not None:
                status = "failed"
                failed_tests.append(f"{path.name} · {location} · {name}")
            elif case.find("skipped") is not None:
                status = "skipped"
            for case_id in cases_for(name):
                yield case_id, status, f"{path.name} · {location} · {name}"
    for path in sorted(directory.glob("evidence-*.json")):
        for case_id, status in json.loads(path.read_text()).items():
            if status not in ("passed", "failed", "skipped"):
                raise ValueError(f"{path}: invalid test status {status}")
            yield case_id, status, path.name


def report(inputs, output, required):
    matrix = json.loads((ROOT / "tests/acceptance/matrix.json").read_text())
    evidence = defaultdict(list)
    malformed = []
    failed_tests = []
    for directory in inputs:
        for case_id, status, detail in read_evidence(directory, malformed, failed_tests):
            if case_id in matrix:
                evidence[case_id].append({"status": status, "source": detail})

    cases = {}
    for case_id, title in matrix.items():
        observations = evidence[case_id]
        observed = {e["status"] for e in observations}
        status = next((s for s in ("failed", "passed", "skipped") if s in observed), "missing")
        cases[case_id] = {"title": title, "status": status, "evidence": observations}
    counts = Counter(case["status"] for case in cases.values())
    output.mkdir(parents=True, exist_ok=True)
    results = {"total": len(cases), "counts": dict(counts), "cases": cases,
               "unreadable_evidence": malformed, "failed_tests": failed_tests}
    (output / "acceptance-matrix.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    lines = ["# Матрица приёмки Dinext Booking", "", f"Всего сценариев — {len(cases)}.", ""]
    lines += [f"- {label} — {counts[status]}" for status, label in LABELS.items()]
    lines.extend(["", "| ID | Сценарий | Результат |", "| --- | --- | --- |"])
    lines.extend(f"| {case_id} | {case['title']} | {LABELS[case['status']]} |" for case_id, case in cases.items())
    lines.extend(["", "Источники отдельных результатов перечислены в `acceptance-matrix.json`.", ""])
    if malformed:
        lines.extend(["Не удалось прочитать часть файлов результатов.", ""])
    (output / "acceptance-matrix.md").write_text("\n".join(lines), encoding="utf-8")
    failed = [case_id for case_id, case in cases.items()
              if case_id in required and case["status"] != "passed"]
    print(f"{counts['passed']}/{len(cases)} scenarios passed")
    if malformed:
        print(*malformed, sep="\n", file=sys.stderr)
    if failed:
        print("Incomplete required scenarios:", ", ".join(failed))
    if failed_tests:
        print(f"{len(failed_tests)} executed tests reported errors or failures.")
    return int(bool(failed or malformed or failed_tests))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("inputs", type=Path, nargs="+")
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--require-all", action="store_true")
    cli.add_argument("--except-case", action="append", default=[])
    args = cli.parse_args()
    ids = json.loads((ROOT / "tests/acceptance/matrix.json").read_text())
    raise SystemExit(report(args.inputs, args.output, set(ids) - set(args.except_case) if args.require_all else set()))
