"""Build a synthetic utility database, seed known defects, and run checks.sql against it.

Everything here is invented: no employer system, schema or record is used. The seed fixes
the data, so the counts are reproducible. Exits non-zero if any check finds a different
number of rows than were seeded, which makes the run a test of the queries themselves.
"""
import json
import random
import re
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

SEED = 20261228
HERE = Path(__file__).parent
EXPECTED = {"wo_closed_without_gis_edit": 7, "gis_edit_late": 4, "retired_without_retire_wo": 3,
            "wo_unknown_asset": 2}


def build(con: sqlite3.Connection) -> None:
    rnd = random.Random(SEED)
    con.executescript("""
        CREATE TABLE assets (asset_id TEXT PRIMARY KEY, asset_type TEXT, material TEXT,
                             status TEXT, install_year INTEGER);
        CREATE TABLE work_orders (wo_id TEXT PRIMARY KEY, asset_id TEXT, wo_type TEXT,
                                  status TEXT, closed_date TEXT);
        CREATE TABLE asset_edits (edit_id INTEGER PRIMARY KEY, asset_id TEXT, wo_id TEXT, edit_date TEXT);
    """)
    types = {"hydrant": ("ductile iron",), "valve": ("ductile iron", "cast iron"),
             "main": ("ductile iron", "cast iron", "PVC"),
             "service": ("copper", "galvanized", "lead", "plastic", "unknown")}
    assets = []
    for i in range(1, 2001):
        t = rnd.choices(list(types), weights=[10, 15, 15, 60])[0]
        assets.append((f"A{i:05d}", t, rnd.choice(types[t]), "active", rnd.randint(1920, 2025)))
    con.executemany("INSERT INTO assets VALUES (?,?,?,?,?)", assets)

    start = date(2026, 1, 5)
    wos, edits = [], []
    picks = rnd.sample(assets, 400)
    for n, a in enumerate(picks, 1):
        wo = f"WO-{26000 + n}"
        kind = rnd.choice(["install", "replace", "retire", "repair"])
        closed = start + timedelta(days=rnd.randint(0, 300))
        wos.append((wo, a[0], kind, "closed", closed.isoformat()))
        if kind != "repair":
            edits.append((a[0], wo, (closed + timedelta(days=rnd.randint(0, 6))).isoformat()))
        if kind in ("retire", "replace"):
            con.execute("UPDATE assets SET status='retired' WHERE asset_id=?", (a[0],))
    # Seeded defects, each matching one requirement.
    drop = rnd.sample([e for e in edits], 7)                       # FR-1: closed, no GIS edit
    edits = [e for e in edits if e not in drop]
    late = rnd.sample(edits, 4)                                    # FR-2: edit more than 10 days late
    edits = [(e[0], e[1], (date.fromisoformat(e[2]) + timedelta(days=rnd.randint(12, 40))).isoformat())
             if e in late else e for e in edits]
    orphans = rnd.sample([a for a in assets if a[0] not in {p[0] for p in picks}], 3)
    for a in orphans:                                              # FR-3: retired, no work order
        con.execute("UPDATE assets SET status='retired' WHERE asset_id=?", (a[0],))
    wos += [("WO-29901", "A09991", "repair", "closed", "2026-06-02"),   # FR-4: unknown asset
            ("WO-29902", "A09992", "install", "open", None)]
    con.executemany("INSERT INTO work_orders VALUES (?,?,?,?,?)", wos)
    con.executemany("INSERT INTO asset_edits (asset_id, wo_id, edit_date) VALUES (?,?,?)", edits)


def queries() -> dict[str, str]:
    text = (HERE / "checks.sql").read_text()
    parts = re.split(r"^-- name: (\w+).*$", text, flags=re.M)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts), 2)}


def main() -> int:
    con = sqlite3.connect(":memory:")
    build(con)
    out, failed = {}, []
    for name, sql in queries().items():
        cur = con.execute(sql)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchall()
        out[name] = {"columns": cols, "rows": rows, "count": len(rows)}
        if name in EXPECTED and len(rows) != EXPECTED[name]:
            failed.append(f"{name}: expected {EXPECTED[name]}, found {len(rows)}")
        if name == "service_material_report" and (len(rows) != 5 or "unknown" not in [r[0] for r in rows]):
            failed.append("service_material_report: expected 5 materials including 'unknown'")
    out["totals"] = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                     for t in ("assets", "work_orders", "asset_edits")}
    print(json.dumps(out, indent=1, default=str))
    for f in failed:
        print("FAIL", f, file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
