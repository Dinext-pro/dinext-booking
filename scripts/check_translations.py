"""Verify the shipped Frappe translation catalog, including TS and Vue sources."""

from __future__ import annotations

import ast
import csv
import json
import re
import runpy
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1] / "dinext_booking"
literal = re.compile(r"""(?<![\w$])(?:__|_)\(\s*(['"])((?:\\.|(?!\1).)*?)\1""")
arguments = re.compile(r"\{(\d+)\}")
keys = set()


def add(value):
    if isinstance(value, str) and value.strip():
        keys.add(value.strip())


for path in root.rglob("*"):
    if "dist" in path.parts or "__pycache__" in path.parts or "tests" in path.parts:
        continue
    if path.suffix in {".js", ".ts", ".vue", ".html", ".py"}:
        for _, value in literal.findall(path.read_text("utf-8")):
            add(value.replace("\\'", "'").replace('\\"', '"'))
    elif path.suffix == ".json" and "dinext_booking" in path.parts[-4:] and "setup_templates" not in path.parts:
        data = json.loads(path.read_text("utf-8"))
        if not isinstance(data, dict) or "doctype" not in data:
            continue
        for label in ("title", "label", "name", "report_name"):
            if data.get("doctype") != "Page" or label != "name":
                add(data.get(label))
        for field in data.get("fields", ()):
            for label in ("label", "description"):
                add(field.get(label))
            if field["fieldtype"] == "Select":
                for choice in field.get("options", "").splitlines():
                    add(choice)
        for entry in data.get("shortcuts", ()):
            add(entry.get("label"))

sources = runpy.run_path(str(root / "integrations" / "dashboard.py"))["dashboard_sources"]()
for source in sources.values():
    for card in source.get("items", ()):
        for field in ("section", "label", "description"):
            add(card.get(field))

office = json.loads((root / "setup_templates" / "office.json").read_text())
for label in (office["base_policy"], office["role_profile"], *office["location_types"]):
    add(label)
for template in office["types"]:
    for label in (template["label"], template["policy_label"], *template["features"]):
        add(label)

# Internal workflow states, stable projected statuses and notification text
# are also presented directly or through dynamic lookups.
for path, variable in ((root / "notifications.py", "EVENT_TEXT"), (root / "approvals.py", "WORKFLOW"),
                       (root / "approvals.py", "PROVIDER"), (root / "approvals.py", "WAITING"),
                       (root / "approvals.py", "APPROVED"), (root / "approvals.py", "REJECTED"),
                       (root / "approvals.py", "CLOSED")):
    module = ast.parse(path.read_text())
    for value in module.body:
        if isinstance(value, ast.Assign) and isinstance(value.targets[0], ast.Name) and value.targets[0].id == variable:
            entry = ast.literal_eval(value.value)
            if isinstance(entry, dict):
                for text in [*entry, *entry.values()]:
                    add(text)
            else:
                add(entry)

for label in ("Confirmed", "Checked In", "Partially Completed", "In Use", "Completed",
              "Pending Approval", "Issued", "Overdue", "Returned", "Released", "No Show", "Rescheduled",
              "DN Booking Meeting Link", "Dinext Booking"):
    add(label)

target = root / "translations" / "ru.csv"
translations = {}
problems = []
if target.is_file():
    with target.open(encoding="utf-8", newline="") as file:
        for row in csv.reader(file):
            if len(row) < 2:
                problems.append("Invalid translation record")
                continue
            source, translated = row[:2]
            identifier = (source, row[2] if len(row) > 2 else "")
            if identifier in translations and translations[identifier] != translated:
                problems.append(f"Conflicting translations for {identifier}")
            if not translated or sorted(arguments.findall(source)) != sorted(arguments.findall(translated)):
                problems.append(f"Invalid translation or placeholders for {identifier}")
            translations[identifier] = translated

missing = sorted(keys - {source for source, context in translations})
if "--list" in sys.argv:
    print("\n".join(missing))
elif problems or missing:
    print("\n".join(problems + [f"Missing: {label}" for label in missing]))
    raise SystemExit(1)
else:
    print(f"Validated {len(keys)} shipped Russian translation keys.")
