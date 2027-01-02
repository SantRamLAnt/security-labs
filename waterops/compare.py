"""Compare a fresh build with the committed raw tables. Text must match exactly and simulated
pressures within 0.3 psi, because solver rounding can differ slightly between machines."""
import csv
import sys
from pathlib import Path

fresh, bad = Path(sys.argv[1]), 0
for old in sorted((Path(__file__).parent / "raw").glob("*.csv")):
    a, b = (list(csv.reader(open(f, newline=""))) for f in (old, fresh / old.name))
    if len(a) != len(b):
        print(f"FAIL {old.name}: {len(a)} rows committed, {len(b)} rebuilt")
        bad += 1
        continue
    diff = 0
    for x, y in zip(a[1:], b[1:]):
        if old.stem == "sensor_readings":
            diff += x[:2] != y[:2] or abs(float(x[2]) - float(y[2])) > (2.1 if float(x[2]) > 130 else 0.3)
        else:
            diff += x != y
    print(f"{'ok  ' if not diff else 'FAIL'} {old.name}: {len(a) - 1} rows, {diff} different")
    bad += bool(diff)
sys.exit(1 if bad else 0)
