"""Build the raw tables for a made-up water utility, "Cedar Hollow".

Nothing here comes from a real utility. The pipe network, hydrants, work orders and sensors
are invented from a fixed seed, and the pressures are SIMULATED with EPA's WNTR package.
There is no SCADA system behind them.

    python waterops/build_raw.py            writes waterops/raw/*.csv
    python waterops/build_raw.py some/dir   writes somewhere else (CI uses this to compare)

Steps: 1) lay out a street grid  2) hang assets on it  3) simulate two weeks of pressure
       4) put loggers on hydrants and plant known mistakes  5) write work orders
"""
import csv
import random
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import wntr

SEED = 20270101
FT, GPM, PSI, INCH = 0.3048, 6.30902e-5, 1.4219702, 0.0254   # to metres, m3/s; metres of head to psi
START = datetime(2026, 9, 14)          # two weeks, hourly
HOURS = 14 * 24
# Four districts across, two down. Ground elevation in feet, and the usual pipe material.
DISTRICTS = {
    "Northgate":   (0, 1, 165, "ductile iron"), "Summit Hill": (1, 1, 252, "cast iron"),
    "Ridge Park":  (2, 1, 247, "ductile iron"), "Eastfield":   (3, 1, 170, "PVC"),
    "Riverside":   (0, 0, 120, "ductile iron"), "Old Town":    (1, 0, 150, "cast iron"),
    "Mill Flats":  (2, 0, 130, "ductile iron"), "Depot":       (3, 0, 140, "PVC"),
}
# Share of an average hour's demand, midnight to 11 pm: a morning and an evening peak.
DAY = [.45, .40, .38, .40, .55, .95, 1.45, 1.70, 1.50, 1.20, 1.05, 1.00,
       1.00, .95, .95, 1.05, 1.25, 1.55, 1.65, 1.45, 1.15, .90, .70, .55]


def network(rnd):
    """A 16 by 8 street grid fed by gravity from one reservoir."""
    wn = wntr.network.WaterNetworkModel()
    wn.add_pattern("use", [DAY[h % 24] * rnd.uniform(.92, 1.08) for h in range(HOURS)])
    place = {}
    for name, (dx, dy, elev, _) in DISTRICTS.items():
        for i in range(4):
            for j in range(4):
                x, y = (dx * 4 + i) * 500, (dy * 4 + j) * 500
                node = f"N{dx * 4 + i:02d}{dy * 4 + j}"
                z = elev + rnd.uniform(-8, 8)
                wn.add_junction(node, base_demand=rnd.uniform(10, 20) * GPM, demand_pattern="use",
                                elevation=z * FT, coordinates=(x, y))
                place[node] = (name, x, y)
    wn.add_reservoir("SOURCE", base_head=340 * FT, coordinates=(-800, 1750))
    wn.add_pipe("TRUNK", "SOURCE", "N003", length=800 * FT, diameter=16 * INCH, roughness=130)
    pipes = []
    for node, (name, x, y) in place.items():
        c, r = int(node[1:3]), int(node[3])
        for c2, r2 in ((c + 1, r), (c, r + 1)):
            other = f"N{c2:02d}{r2}"
            if other in place:
                pid = f"M-{len(pipes) + 1:04d}"
                big = r == 3 and r2 == 3
                dia = 12 if big else rnd.choice((6, 8, 8))
                rough = 85 if DISTRICTS[name][3] == "cast iron" else 130
                wn.add_pipe(pid, node, other, length=500 * FT, diameter=dia * INCH, roughness=rough)
                pipes.append((pid, node, other, dia))
    return wn, place, pipes


def simulate(wn, break_node):
    """Hourly pressure in psi at every junction, with one main break on days 9 and 10."""
    wn.options.hydraulic.demand_model = "PDD"
    wn.options.hydraulic.required_pressure = 20 / PSI
    wn.options.time.duration = (HOURS - 1) * 3600
    wn.options.time.hydraulic_timestep = wn.options.time.report_timestep = 3600
    wn.options.time.pattern_timestep = 3600
    wn.get_node(break_node).add_leak(wn, area=.0045, start_time=(8 * 24 + 5) * 3600, end_time=(9 * 24 + 15) * 3600)
    return wntr.sim.WNTRSimulator(wn).run_sim().node["pressure"] * PSI


def assets(rnd, place, pipes):
    rows = []
    for pid, a, b, dia in pipes:
        d, x, y = place[a]
        _, x2, y2 = place[b]
        mat = DISTRICTS[d][3] if rnd.random() < .8 else rnd.choice(("ductile iron", "PVC"))
        year = {"cast iron": (1925, 1962), "ductile iron": (1968, 2010), "PVC": (1985, 2024)}[mat]
        rows.append([pid, "main", d, mat, dia, rnd.randint(*year), "active", (x + x2) // 2, (y + y2) // 2])
    for kind, pre, share in (("hydrant", "H", .75), ("valve", "V", .85)):
        for n, (node, (d, x, y)) in enumerate(place.items(), 1):
            if rnd.random() < share:
                rows.append([f"{pre}-{n:04d}", kind, d, "ductile iron", 6 if kind == "hydrant" else 8,
                             rnd.randint(1955, 2024), "active", x + (12 if kind == "hydrant" else -8), y + 10])
    for r in rnd.sample([r for r in rows if r[1] == "main"], 9):       # planted: material never recorded
        r[3] = "unknown"
    for r in rnd.sample([r for r in rows if r[1] == "valve"], 6):      # planted: no install year
        r[5] = ""
    return rows


def loggers(rnd, rows, place, psi):
    """Four pressure loggers per district, each on a hydrant, then six planted lookup mistakes."""
    node_at = {(x, y): n for n, (_, x, y) in place.items()}
    by_d = {d: [r for r in rows if r[1] == "hydrant" and r[2] == d] for d in DISTRICTS}
    sensors, lookup, tag_node, n = [], {}, {}, 0
    for d in DISTRICTS:
        for h in rnd.sample(by_d[d], 4):
            n += 1
            tag = f"PT-{100 + n}"
            sensors.append([tag, d, h[7] + rnd.randint(-6, 6), h[8] + rnd.randint(-6, 6), "psi"])
            lookup[tag] = h[0]
            tag_node[tag] = node_at[(h[7] - 12, h[8] - 10)]
    tags = {d: [s[0] for s in sensors if s[1] == d] for d in DISTRICTS}
    used = set(lookup.values())
    spare = {d: [h for h in by_d[d] if h[0] not in used] for d in DISTRICTS}
    del lookup[tags["Northgate"][0]], lookup[tags["Depot"][1]]          # 2 with no lookup row
    lookup[tags["Mill Flats"][2]] = "H-0999"                            # 1 pointing at nothing
    gone = next(r for r in rows if r[0] == lookup[tags["Eastfield"][3]])
    gone[6] = "retired"                                                 # 1 on a retired hydrant
    lookup[tags["Summit Hill"][1]] = spare["Old Town"][0][0]            # 1 on a hydrant across town
    lookup[tags["Riverside"][1]] = lookup[tags["Riverside"][0]]         # 1 sharing its neighbor's hydrant
    next(s for s in sensors if s[0] == tags["Ridge Park"][2])[4] = "kPa"   # 1 logger set to kPa
    readings = []
    for tag, d, _, _, unit in sensors:
        for h in range(HOURS):
            v = psi[tag_node[tag]].iloc[h] + rnd.gauss(0, .4)
            if tag == tags["Eastfield"][0] and 100 <= h < 172:          # 72 hours offline
                continue
            if tag == tags["Mill Flats"][0] and 200 <= h < 248:         # 48 hours stuck
                v = 88.8
            readings.append([tag, (START + timedelta(hours=h)).strftime("%Y-%m-%d %H:%M"),
                             round(v / .1450377, 1) if unit == "kPa" else round(v, 1)])
    return sensors, sorted(lookup.items()), readings


def work_orders(rnd, rows, break_asset):
    """Ordinary work lands on different assets. Repeats are planted, and only in known places."""
    fix = {"main": ("leak repair", "main break"), "hydrant": ("hydrant repair",), "valve": ("valve repair",)}
    plan = {"main": "leak survey", "hydrant": "hydrant flush", "valve": "valve exercise"}
    live, wos = [r for r in rows if r[6] == "active"], []

    def add(asset_id, kind, cls, day=None):
        opened = date(2026, 1, 5) + timedelta(days=rnd.randint(0, 340) if day is None else day)
        wos.append([asset_id, kind, cls, opened, opened + timedelta(days=rnd.randint(0, 12))])

    def mains(d):        # in the two old districts the mains that keep failing are the cast iron ones
        old = d in ("Summit Hill", "Old Town")
        return [r for r in live if r[2] == d and r[1] == "main" and r[0] != break_asset
                and (r[3] == "cast iron" or not old)]

    repeat = {d: rnd.sample(mains(d), k)
              for d, k in {"Summit Hill": 6, "Old Town": 7, "Riverside": 1, "Depot": 1}.items()}
    busy = {r[0] for g in repeat.values() for r in g} | {break_asset}
    for r in rnd.sample([r for r in live if r[0] not in busy], 105):
        add(r[0], rnd.choice(fix[r[1]]), "corrective")
    for r in rnd.sample(live, 210):
        add(r[0], plan[r[1]], "preventive")
    for d, group in repeat.items():
        for r in group:
            for _ in range(rnd.choice((2, 3, 3, 4)) if d in ("Summit Hill", "Old Town") else 2):
                add(r[0], rnd.choice(fix["main"]), "corrective")
    add(break_asset, "main break", "corrective", (START.date() - date(2026, 1, 5)).days + 8)
    wos.sort(key=lambda w: w[3])
    out = [[f"WO-{n:05d}", *w[:3], w[3].isoformat(), w[4].isoformat()] for n, w in enumerate(wos, 1)]
    flaws = rnd.sample([w for w in out if w[2] in plan.values()], 9)
    for k, w in enumerate(flaws):
        if k < 5:
            w[1] = f"M-9{k:03d}"                                        # planted: 5 on assets not in GIS
        else:
            w[5] = (date.fromisoformat(w[4]) - timedelta(days=rnd.randint(1, 20))).isoformat()  # 4 closed before opened
    return out


def write(folder, name, header, rows):
    with open(folder / f"{name}.csv", "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def main():
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "raw"
    folder.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(SEED)
    wn, place, pipes = network(rnd)
    brk = next(p for p in pipes if place[p[1]][0] == place[p[2]][0] == "Summit Hill")
    psi = simulate(wn, brk[1])
    rows = assets(rnd, place, pipes)
    sensors, lookup, readings = loggers(rnd, rows, place, psi)
    wos = work_orders(rnd, rows, brk[0])
    write(folder, "gis_assets", ["asset_id", "asset_type", "district", "material", "diameter_in",
                                 "install_year", "status", "x_ft", "y_ft"], rows)
    write(folder, "sensors", ["sensor_tag", "district", "x_ft", "y_ft", "unit"], sensors)
    write(folder, "sensor_asset_lookup", ["sensor_tag", "asset_id"], lookup)
    write(folder, "sensor_readings", ["sensor_tag", "reading_time", "value"], readings)
    write(folder, "work_orders", ["wo_id", "asset_id", "work_type", "work_class", "opened", "closed"], wos)
    print(f"assets {len(rows)}  sensors {len(sensors)}  readings {len(readings)}  work orders {len(wos)}")


if __name__ == "__main__":
    main()
