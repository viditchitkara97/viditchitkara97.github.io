#!/usr/bin/env python3
"""Per-run report from the eufy C28 logger DB. Stdlib only.
Usage: python3 analysis.py [--db data/sim.db] [--run N]"""
import argparse, json, math, os, sqlite3, sys
HERE = os.path.dirname(os.path.abspath(__file__))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(HERE, "data", "eufy_c28.db"))
    ap.add_argument("--run", type=int, default=None)
    a = ap.parse_args()
    if not os.path.exists(a.db):
        sys.exit(f"No DB at {a.db} - run logger.py --simulate or start logging first.")
    db = sqlite3.connect(a.db); db.row_factory = sqlite3.Row
    runs = db.execute("SELECT * FROM runs WHERE (? IS NULL OR id=?) ORDER BY id DESC",
                      (a.run, a.run)).fetchall()
    if not runs: sys.exit("No runs recorded yet.")
    for r in runs:
        print(f"\n=== Run #{r['id']} [{r['status']}] {r['started_at']} -> {r['ended_at'] or '...'} ===")
        dur = r["duration_s"] or 0
        batt = "battery n/a (history import)"
        if r["battery_start"] is not None and r["battery_end"] is not None:
            batt = (f"Battery: {r['battery_start']}% -> {r['battery_end']}% "
                    f"({r['battery_start']-r['battery_end']:.1f}% drain"
                    + (f", {(r['battery_start']-r['battery_end'])/r['area_m2']:.2f}%/m2" if r["area_m2"] else "") + ")")
        print(f"Duration: {dur/60:.1f} min | Area: {r['area_m2']} m2 | {batt}")
        segs = db.execute("SELECT room,SUM(duration_s) d,SUM(samples) n FROM room_segments "
                          "WHERE run_id=? GROUP BY room ORDER BY MIN(entered_at)", (r["id"],)).fetchall()
        if segs:
            print("Per-room time:")
            for s in segs: print(f"  {s['room']}: {s['d']/60:.1f} min ({s['n']} samples)")
        pos = db.execute("SELECT x,y FROM position_samples WHERE run_id=? AND x IS NOT NULL ORDER BY ts",
                         (r["id"],)).fetchall()
        if len(pos) > 1:
            path = sum(math.hypot(pos[i][0]-pos[i-1][0], pos[i][1]-pos[i-1][1]) for i in range(1, len(pos)))
            xs = [p[0] for p in pos]; ys = [p[1] for p in pos]
            bbox = (max(xs)-min(xs)) * (max(ys)-min(ys))
            print(f"Coverage proxy: {len(pos)} position samples, path length {path:.0f} map-units, "
                  f"bounding box {bbox:.0f} sq-units"
                  + (f", area/bbox={r['area_m2']/bbox:.2f}" if bbox and r["area_m2"] else ""))
        else:
            print("Coverage proxy: no coordinates exposed by this fork (map image only).")
        errs = db.execute("SELECT * FROM events WHERE run_id=? AND kind='error'", (r["id"],)).fetchall()
        print(f"Errors: {len(errs)}")
        for e in errs:
            print(f"  {e['ts']} {e['description']} at ({e['x']},{e['y']}) room={e['room']}")
        dock = db.execute("SELECT kind,COUNT(*) n FROM dock_events WHERE run_id=? GROUP BY kind",
                          (r["id"],)).fetchall()
        print("Dock events: " + (", ".join(f"{d['kind']} x{d['n']}" for d in dock) or "none"))
        cons = db.execute("SELECT component,life_remaining_hours FROM consumables_snapshots "
                          "WHERE run_id=? ORDER BY ts DESC", (r["id"],)).fetchall()
        seen = {}
        for c in cons: seen.setdefault(c["component"], c["life_remaining_hours"])
        if seen: print("Consumables (h left): " + ", ".join(f"{k}={v:.0f}" for k, v in seen.items()))
    lt = db.execute("SELECT * FROM lifetime_snapshots ORDER BY ts DESC LIMIT 1").fetchone()
    if lt:
        print(f"\nLifetime: {lt['total_area_m2']} m2, {lt['total_time_min']} min, {lt['total_count']} cleans")

if __name__ == "__main__":
    main()
