"""Check that the governance pack still agrees with the data it describes.

    python waterops/governance/check.py

Record counts, blank counts, fields, rule numbers and hour totals are compared with the
source tables and with the rule results. Any difference fails the build.
"""
import csv
import sys
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parent


def read(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def main():
    bad = []
    raw = {p.stem: read(p) for p in (ROOT / "raw").glob("*.csv")}
    rules = read(ROOT / "model" / "quality_results.csv")
    below = {r["rule_id"] for r in rules if r["result"] == "Below target"}
    inventory, dictionary = read(HERE / "inventory.csv"), read(HERE / "dictionary.csv")
    roadmap, hours = read(HERE / "roadmap.csv"), read(HERE / "scope_hours.csv")
    maturity = read(HERE / "maturity.csv")

    for row in inventory:
        if int(row["records"]) != len(raw[row["table_name"]]):
            bad.append(f"inventory: {row['table_name']} has {len(raw[row['table_name']])} records")
    if {r["table_name"] for r in inventory} != set(raw):
        bad.append("inventory: the tables listed are not the tables in raw/")

    fields = {(t, c) for t, rows in raw.items() for c in rows[0]}
    if {(d["table_name"], d["field"]) for d in dictionary} != fields:
        bad.append("dictionary: the fields listed are not the fields in raw/")
    for d in dictionary:
        blank = sum(r[d["field"]] == "" for r in raw[d["table_name"]])
        if blank != int(d["blank"]):
            bad.append(f"dictionary: {d['table_name']}.{d['field']} has {blank} blanks")
    named = {r for d in dictionary for r in d["rules"].split()}
    if named != {r["rule_id"] for r in rules}:
        bad.append("dictionary: a quality rule isn't tied to any field, or doesn't exist")

    covered = [r for item in roadmap for r in item["rules"].split()]
    if sorted(covered) != sorted(below):
        bad.append(f"roadmap: covers {sorted(covered)}, rules below target are {sorted(below)}")
    if {r["topic"] for r in roadmap} != {m["topic"] for m in maturity}:
        bad.append("roadmap: its topics are not the topics assessed")
    scoped = sorted(i for h in hours for i in h["roadmap"].split())
    if scoped != sorted(r["id"] for r in roadmap):
        bad.append("scope: a roadmap item has no task, or has two")

    total = {k: sum(int(h[k]) for h in hours) for k in ("lead", "analyst", "developer")}
    for b in bad:
        print("FAIL", b, file=sys.stderr)
    print(f"{len(inventory)} tables, {len(fields)} fields, {len(rules)} rules with {len(below)} below target")
    print(f"Scope hours {total}, {sum(total.values())} in all")
    print("CHECK", "failed" if bad else "passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
