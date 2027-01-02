"""Would larger mains fix the low pressure? Run the same model with bigger pipes and compare.

    python waterops/what_if.py            prints the comparison and writes model/what_if.csv
    python waterops/what_if.py --check    fails if the result differs from the committed file

Everything else stays the same: ground elevation, demand, main break, loggers and lookup table.
"""
import csv
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

import build_raw
import prepare

HERE = Path(__file__).parent
NEXT_SIZE = {6: 8, 8: 10, 12: 16, 16: 16}          # inches
CASES = {
    "Mains as they are": lambda inches: inches,
    "Every main one size larger": lambda inches: NEXT_SIZE[round(inches)],
    "Every main twice as wide": lambda inches: 2 * inches,
}
simulate = build_raw.simulate


def pressure_by_district(resize):
    """Rebuild the tables with resized mains, then ask the same question."""
    def resized(wn, break_node):
        for name in wn.pipe_name_list:
            pipe = wn.get_link(name)
            pipe.diameter = resize(pipe.diameter / build_raw.INCH) * build_raw.INCH
        return simulate(wn, break_node)

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for sql in HERE.glob("*.sql"):
            shutil.copy(sql, tmp)
        build_raw.simulate, sys.argv = resized, ["build_raw.py", str(tmp / "raw")]
        build_raw.main()
        prepare.HERE = tmp
        con = sqlite3.connect(":memory:")
        prepare.load(con)
        con.executescript((tmp / "match.sql").read_text())
        return {row[0]: row[2] for row in con.execute((tmp / "answer.sql").read_text())}


def main():
    check = "--check" in sys.argv
    source_ft = 340
    rows = []
    for district in ("Summit Hill", "Ridge Park"):
        ground = build_raw.DISTRICTS[district][2]
        rows.append([district, ground, round((source_ft - ground) * build_raw.FT * build_raw.PSI, 1)])
    for resize in CASES.values():
        result = pressure_by_district(resize)
        for row in rows:
            row.append(result[row[0]])
    table = [["district", "ground_ft", "psi_with_no_flow"] + [f"pct_under_35: {c}" for c in CASES]] + rows
    for row in table:
        print(row)
    path = HERE / "model" / "what_if.csv"
    if check:
        with open(path, newline="") as f:
            same = list(csv.reader(f)) == [[str(v) for v in row] for row in table]
        print("CHECK", "passed" if same else "failed")
        return 0 if same else 1
    with open(path, "w", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows(table)
    return 0


if __name__ == "__main__":
    sys.exit(main())
