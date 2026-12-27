#!/usr/bin/env python3
"""Per-clean logger for eufy Omni C28 via Home Assistant REST API. Stdlib only.

Real mode:  HA_TOKEN=<long-lived token> python3 logger.py --config config.json
Simulate:   python3 logger.py --simulate [--db data/sim.db]
Token comes from env var HA_TOKEN only; never put it in config or chat.
"""
import argparse, json, math, os, sqlite3, sys, time, urllib.request
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
CLEANING = {"cleaning", "mopping", "vacuum_mop", "spot_cleaning", "room_cleaning"}
DOCK_KINDS = {"emptying": "empty", "washing": "wash", "drying": "dry",
              "refilling": "refill", "charging": "charge_start", "docked": "dock"}

def now_iso(dt=None):
    return (dt or datetime.now(timezone.utc)).isoformat()

def fnum(v):
    try: return float(v)
    except (TypeError, ValueError): return None

class LoggerCore:
    """Ingests normalized snapshots; shared by real polling and simulation.
    Snapshot: {ts, vacuum_state, battery, status, error, area_m2, map_id,
               x, y, heading, room, consumables:{name:hours}, lifetime:{...}}"""
    def __init__(self, db_path):
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self.db = sqlite3.connect(db_path)
        self.db.executescript(open(os.path.join(HERE, "schema.sql")).read())
        self.run_id = None; self.run_start = None
        self.last_state = None; self.last_status = ""; self.last_error = None; self.last_room = None
        self.room_entered = None; self.room_samples = 0; self.rooms = []
        self.battery_start = None; self.simulated = False; self.max_area = None

    def _start_run(self, s):
        cur = self.db.execute(
            "INSERT INTO runs(started_at,status,trigger,map_id,battery_start) VALUES(?,?,?,?,?)",
            (s["ts"], "running", s.get("trigger", "unknown"), s.get("map_id"), s.get("battery")))
        self.run_id = cur.lastrowid; self.run_start = s["ts"]
        self.battery_start = s.get("battery"); self.rooms = []; self.max_area = s.get("area_m2")
        print(f"[{s['ts']}] run #{self.run_id} started")

    def _close_room(self, ts):
        if self.last_room and self.run_id:
            dur = (datetime.fromisoformat(ts) - datetime.fromisoformat(self.room_entered)).total_seconds()
            self.db.execute("INSERT INTO room_segments(run_id,room,entered_at,exited_at,duration_s,samples) VALUES(?,?,?,?,?,?)",
                            (self.run_id, self.last_room, self.room_entered, ts, dur, self.room_samples))
        self.last_room = None; self.room_samples = 0

    def _end_run(self, s, status="completed"):
        if not self.run_id: return
        self._close_room(s["ts"])
        dur = (datetime.fromisoformat(s["ts"]) - datetime.fromisoformat(self.run_start)).total_seconds()
        area = self.max_area if self.max_area is not None else s.get("area_m2")
        self.db.execute("UPDATE runs SET ended_at=?,status=?,area_m2=?,duration_s=?,battery_end=?,rooms_json=? WHERE id=?",
                        (s["ts"], status, area, dur, s.get("battery"),
                         json.dumps(self.rooms), self.run_id))
        self._snapshot_consumables(s); self._snapshot_lifetime(s)
        print(f"[{s['ts']}] run #{self.run_id} ended ({status}, {dur:.0f}s)")
        self.run_id = None

    def _snapshot_consumables(self, s):
        for name, hours in (s.get("consumables") or {}).items():
            if hours is not None:
                self.db.execute("INSERT INTO consumables_snapshots(run_id,ts,component,life_remaining_hours) VALUES(?,?,?,?)",
                                (self.run_id, s["ts"], name, hours))

    def _snapshot_lifetime(self, s):
        lt = s.get("lifetime") or {}
        if any(v is not None for v in lt.values()):
            self.db.execute("INSERT INTO lifetime_snapshots(ts,total_area_m2,total_time_min,total_count) VALUES(?,?,?,?)",
                            (s["ts"], lt.get("total_area"), lt.get("total_time"), lt.get("total_count")))

    def process(self, s):
        state = (s.get("vacuum_state") or s.get("status") or "").lower()
        if state in ("", "unknown", "unavailable"):
            return  # HA/entity outage: keep last_state so the run can still close on recovery
        status_txt = (s.get("status") or state).lower()
        if state in CLEANING and not self.run_id:
            self._start_run(s)
        if self.run_id and s.get("area_m2") is not None:
            self.max_area = max(self.max_area or 0, s["area_m2"])
        # dock events on status transitions
        for key, kind in DOCK_KINDS.items():
            if key in status_txt and key not in self.last_status:
                self.db.execute("INSERT INTO dock_events(run_id,ts,kind) VALUES(?,?,?)",
                                (self.run_id, s["ts"], kind))
        # errors
        err = s.get("error")
        if err and str(err).lower() not in ("none", "no error", "0", "unknown", "unavailable") and err != self.last_error:
            self.db.execute("INSERT INTO events(run_id,ts,kind,description,x,y,room) VALUES(?,?,?,?,?,?,?)",
                            (self.run_id, s["ts"], "error", str(err), s.get("x"), s.get("y"), s.get("room")))
            print(f"[{s['ts']}] ERROR: {err} at ({s.get('x')},{s.get('y')}) room={s.get('room')}")
        self.last_error = err
        if self.run_id:
            self.db.execute("INSERT INTO position_samples(run_id,ts,x,y,heading,room,state,source) VALUES(?,?,?,?,?,?,?,?)",
                            (self.run_id, s["ts"], s.get("x"), s.get("y"), s.get("heading"),
                             s.get("room"), state, s.get("source", "ha_entity")))
            if s.get("battery") is not None:
                self.db.execute("INSERT INTO battery_samples(run_id,ts,level_pct,charging,state) VALUES(?,?,?,?,?)",
                                (self.run_id, s["ts"], s["battery"], 1 if "charging" in status_txt else 0, state))
            room = s.get("room")
            if room and room != self.last_room:
                self._close_room(s["ts"])
                self.last_room = room; self.room_entered = s["ts"]; self.room_samples = 0
                if room not in self.rooms: self.rooms.append(room)
            if room: self.room_samples += 1
            mid_dock = any(k in status_txt for k in ("washing", "emptying", "drying", "refilling"))
            if state in ("docked", "idle", "charging") and not mid_dock and \
                    self.last_state in CLEANING | {"returning", "paused"}:
                self._end_run(s)
            elif state == "error":
                self._end_run(s, status="error")
        self.last_state = state if state not in ("returning", "paused") else self.last_state
        if state in ("returning", "paused") and self.run_id:
            self.last_state = state
        self.last_status = status_txt
        self.db.commit()

# ---------- Home Assistant REST polling ----------
def ha_state(base, token, entity):
    req = urllib.request.Request(f"{base}/api/states/{entity}",
                                 headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.load(r)
    except Exception as e:
        print(f"warn: {entity}: {e}", file=sys.stderr); return None

def poll_forever(cfg):
    token = os.environ.get("HA_TOKEN")
    if not token:
        sys.exit("Set HA_TOKEN env var to a Home Assistant long-lived access token "
                 "(HA profile > Security > Long-lived access tokens). Never paste it in chat.")
    base = cfg["ha_url"].rstrip("/"); ent = cfg["entities"]
    core = LoggerCore(cfg.get("db_path", "data/eufy_c28.db"))
    print(f"Polling {base} every {cfg.get('poll_seconds',5)}s. Ctrl-C to stop.")
    while True:
        vac = ha_state(base, token, ent["vacuum"]) or {}
        attrs = vac.get("attributes", {})
        def val(key):
            e = ent.get(key)
            if not e: return None
            st = ha_state(base, token, e)
            return st.get("state") if st else None
        core.process({
            "ts": now_iso(), "vacuum_state": vac.get("state"),
            "battery": (lambda b: b if b is not None else fnum(attrs.get("battery_level")))(fnum(val("battery"))),
            "status": val("status"), "error": val("error"),
            "area_m2": fnum(val("cleaning_area")), "map_id": val("active_map"),
            "x": fnum(attrs.get("x")), "y": fnum(attrs.get("y")),
            "heading": fnum(attrs.get("heading")), "room": attrs.get("room"),
            "consumables": {k: fnum(val2) for k, e in (ent.get("consumables") or {}).items()
                            for val2 in [(ha_state(base, token, e) or {}).get("state")]},
            "lifetime": {"total_area": fnum(val("total_area")),
                         "total_time": fnum(val("total_time")),
                         "total_count": fnum(val("total_count"))},
        })
        time.sleep(cfg.get("poll_seconds", 5))

# ---------- Simulation ----------
def simulate(db_path):
    core = LoggerCore(db_path); core.simulated = True
    t0 = datetime.now(timezone.utc).replace(microsecond=0)
    rooms = [("Kitchen", 0, 0), ("Living Room", 60, 10), ("Bedroom", 110, 40)]
    battery, area, step = 92.0, 0.0, 0
    cons = {"filter": 340.0, "side_brush": 170.0, "rolling_brush": 350.0, "mop": 165.0}
    def snap(dt, state, status, room=None, x=None, y=None, error=None):
        return {"ts": now_iso(dt), "vacuum_state": state, "status": status,
                "battery": round(battery, 1), "error": error, "area_m2": round(area, 1),
                "map_id": "1", "x": x, "y": y, "heading": 90.0, "room": room,
                "trigger": "simulate", "source": "simulate",
                "consumables": dict(cons),
                "lifetime": {"total_area": 1234.5 + area, "total_time": 4567.0, "total_count": 89}}
    core.process(snap(t0, "docked", "charging"))
    for ri, (room, ox, oy) in enumerate(rooms):
        for i in range(24):  # 24 samples x 5s = 2 min per room, lawnmower path
            step += 1; battery -= 0.35; area += 0.55
            x = ox + (i % 8) * 4.0; y = oy + (i // 8) * 5.0
            err = "Wheel Stuck" if (room == "Living Room" and i == 13) else None
            core.process(snap(t0 + timedelta(seconds=5 * step), "cleaning", "cleaning", room, x, y, err))
            if err:  # brief pause, self-recover
                step += 1
                core.process(snap(t0 + timedelta(seconds=5 * step), "paused", "paused", room, x, y))
        if ri == 0:  # mid-run dock wash + empty
            for kind in ("returning", "washing", "emptying"):
                step += 1
                core.process(snap(t0 + timedelta(seconds=5 * step),
                                  "returning" if kind == "returning" else "docked", kind))
    step += 1
    core.process(snap(t0 + timedelta(seconds=5 * step), "returning", "returning"))
    step += 1
    core.process(snap(t0 + timedelta(seconds=5 * step), "docked", "charging"))
    core.db.execute("UPDATE runs SET status='simulated' WHERE status='completed'")
    core.db.commit()
    print(f"Simulation written to {db_path}")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(HERE, "config.json"))
    ap.add_argument("--simulate", action="store_true")
    ap.add_argument("--db", default=None)
    a = ap.parse_args()
    if a.simulate:
        simulate(a.db or os.path.join(HERE, "data", "sim.db"))
    else:
        cfg = json.load(open(a.config))
        if a.db: cfg["db_path"] = a.db
        if not os.path.isabs(cfg.get("db_path", "")):
            cfg["db_path"] = os.path.join(HERE, cfg.get("db_path", "data/eufy_c28.db"))
        poll_forever(cfg)
