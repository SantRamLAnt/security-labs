"""Load the raw tables into SQLite, match sensors to assets, run the quality rules, answer the question.

    python waterops/prepare.py            writes waterops/model/*.csv, which Power BI reads
    python waterops/prepare.py --check    also fails if any rule finds a different number of
                                          problems than build_raw.py planted

The planted counts are the test: if a query is wrong, its count is wrong.
"""
import csv
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).parent
PLANTED = {"Q01": 9, "Q02": 6, "Q03": 0, "Q04": 0, "Q05": 4, "Q06": 5, "Q07": 2, "Q08": 2,
           "Q09": 2, "Q10": 1, "Q11": 1, "Q12": 1, "Q13": 1}
MATCHES = {"Matched": 26, "No lookup row": 2, "Asset not in GIS": 1, "Asset retired": 1, "Over 100 ft away": 2}
ANSWER = {"Summit Hill": "Both", "Ridge Park": "Low pressure only", "Old Town": "Repeat work only"}
TYPES = {"diameter_in": "INTEGER", "x_ft": "INTEGER", "y_ft": "INTEGER", "value": "REAL"}


def load(con):
    for path in sorted((HERE / "raw").glob("*.csv")):
        with open(path, newline="") as f:
            rows = list(csv.reader(f))
        cols = ", ".join(f"{c} {TYPES.get(c, 'TEXT')}" for c in rows[0])
        con.execute(f"CREATE TABLE {path.stem} ({cols})")
        con.executemany(f"INSERT INTO {path.stem} VALUES ({','.join('?' * len(rows[0]))})", rows[1:])


def run_rules(con):
    text = (HERE / "quality_rules.sql").read_text()
    out = []
    for block in text.split("-- rule: ")[1:]:
        head, checked, query = block.split("\n", 2)
        rule, dim, table, target, words = [p.strip() for p in head.split("|")]
        total = con.execute(checked.replace("-- checked: ", "")).fetchone()[0]
        failed = len(con.execute(re.sub(r"^--.*$", "", query, flags=re.M)).fetchall())
        pct = round(100 * (total - failed) / total, 1)
        out.append([rule, dim, table, words, total, failed, pct, int(target),
                    "Meets target" if pct >= int(target) else "Below target"])
    return out


def save(con, name, sql):
    cur = con.execute(sql)
    write(name, [d[0] for d in cur.description], cur.fetchall())


def write(name, header, rows):
    (HERE / "model").mkdir(exist_ok=True)
    with open(HERE / "model" / f"{name}.csv", "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def main():
    con = sqlite3.connect(":memory:")
    load(con)
    con.executescript((HERE / "match.sql").read_text())
    rules = run_rules(con)
    save(con, "districts", "SELECT DISTINCT district FROM gis_assets ORDER BY district")
    save(con, "assets", "SELECT * FROM gis_assets ORDER BY asset_id")
    save(con, "work_orders", "SELECT * FROM work_orders ORDER BY wo_id")
    save(con, "sensors", "SELECT m.*, s.unit, s.x_ft, s.y_ft FROM sensor_match m JOIN sensors s USING (sensor_tag)")
    save(con, "pressure", "SELECT * FROM pressure ORDER BY sensor_tag, reading_time")
    write("quality_results", ["rule_id", "dimension", "table_name", "rule", "checked", "failed",
                              "pass_pct", "target_pct", "result"], rules)
    answer = (HERE / "answer.sql").read_text()
    save(con, "answer", answer)

    print("Quality rules")
    for r in rules:
        print(f"  {r[0]}  {r[5]:>3} of {r[4]:>3} failed  {r[6]:>5}%  target {r[7]:>3}%  {r[8]:<13} {r[3]}")
    found = dict(con.execute("SELECT match_status, COUNT(*) FROM sensor_match GROUP BY 1"))
    print("Sensor matches", found)
    print("Answer")
    got = {}
    for row in con.execute(answer):
        got[row[0]] = row[8]
        print(f"  {row[0]:<12} {row[2]:>5}% under 35 psi  min {row[3]:>5}  {row[6]:>2} repeat work orders on"
              f" {row[5]} assets  {row[7]:>5} per 100  {row[8]}")
    naive = con.execute("""SELECT ROUND(100.0 * AVG(r.pressure_psi < 35), 1) FROM pressure r
        JOIN sensor_match m USING (sensor_tag) WHERE m.asset_district = 'Old Town'""").fetchone()[0]
    print(f"Without the match checks, Old Town would show {naive}% under 35 psi")

    if "--check" in sys.argv:
        bad = [f"{r[0]}: planted {PLANTED[r[0]]}, found {r[5]}" for r in rules if r[5] != PLANTED[r[0]]]
        bad += [f"matches: expected {MATCHES}, found {found}"] if found != MATCHES else []
        bad += [f"{d}: expected {ANSWER.get(d, 'Neither')}, found {v}" for d, v in got.items()
                if v != ANSWER.get(d, "Neither")]
        for b in bad:
            print("FAIL", b, file=sys.stderr)
        print("CHECK", "failed" if bad else f"passed: {len(rules)} rules, 32 sensors, {len(got)} districts")
        return 1 if bad else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
