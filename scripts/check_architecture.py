"""Check app-owned source constraints and metadata references."""

import ast
import json
from pathlib import Path

package = Path("dinext_booking")
errors = []
models = {}
for path in package.glob("dinext_booking/doctype/*/*.json"):
    doc = json.loads(path.read_text())
    models[doc["name"]] = doc
    fields = [field["fieldname"] for field in doc["fields"]]
    if len(set(fields)) != len(fields) or fields != doc["field_order"]:
        errors.append(f"{path}: invalid field order")
    if doc.get("istable") and any(f["fieldtype"].startswith("Table") for f in doc["fields"]):
        errors.append(f"{path}: nested child table")
    if not path.with_suffix(".py").is_file():
        errors.append(f"{path}: controller missing")
for path in package.rglob("*.py"):
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("sql", "multisql"):
            errors.append(f"{path}:{node.lineno}: use the Frappe ORM or Query Builder")
for model in models.values():
    for field in model["fields"]:
        reference = field.get("options","")
        if field["fieldtype"] in ("Link","Table") and reference.startswith("DN ") and reference not in models:
            errors.append(f"{model['name']}: missing local dependency {reference}")
if errors:
    print("\n".join(errors))
    raise SystemExit(1)
print(f"Validated {len(models)} Booking DocTypes and Python persistence rules.")
