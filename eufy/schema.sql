-- eufy Omni C28 per-clean logger schema (SQLite)
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at TEXT NOT NULL,          -- ISO8601 UTC
  ended_at TEXT,
  status TEXT NOT NULL DEFAULT 'running',  -- running|completed|error|interrupted|simulated
  trigger TEXT,                      -- schedule|manual|app|ha|simulate|unknown
  mode TEXT,                         -- vacuum|mop|vacuum_mop|scene/room label
  scene TEXT,
  map_id TEXT,
  area_m2 REAL,                      -- firmware-reported cleaning area at end
  duration_s REAL,
  battery_start REAL,
  battery_end REAL,
  rooms_json TEXT,                   -- JSON list of rooms visited
  notes TEXT
);

CREATE TABLE IF NOT EXISTS position_samples (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER REFERENCES runs(id),
  ts TEXT NOT NULL,
  x REAL, y REAL,                    -- map coordinates if exposed; else NULL
  heading REAL,
  room TEXT,
  state TEXT,                        -- cleaning|returning|paused|docked|...
  source TEXT                        -- ha_entity|map_camera|simulate
);
CREATE INDEX IF NOT EXISTS idx_pos_run_ts ON position_samples(run_id, ts);

CREATE TABLE IF NOT EXISTS room_segments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL REFERENCES runs(id),
  room TEXT NOT NULL,
  entered_at TEXT NOT NULL,
  exited_at TEXT,
  duration_s REAL,
  samples INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER REFERENCES runs(id),
  ts TEXT NOT NULL,
  kind TEXT NOT NULL,                -- error|stuck|status|info
  code TEXT,
  description TEXT,
  x REAL, y REAL, room TEXT,
  raw_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_run ON events(run_id, ts);

CREATE TABLE IF NOT EXISTS dock_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER REFERENCES runs(id),
  ts TEXT NOT NULL,
  kind TEXT NOT NULL,                -- empty|wash|dry|refill|charge_start|charge_end|dock|undock
  duration_s REAL,
  raw_json TEXT
);

CREATE TABLE IF NOT EXISTS battery_samples (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER REFERENCES runs(id),
  ts TEXT NOT NULL,
  level_pct REAL,
  charging INTEGER,                  -- 0/1
  state TEXT
);
CREATE INDEX IF NOT EXISTS idx_batt_run ON battery_samples(run_id, ts);

CREATE TABLE IF NOT EXISTS consumables_snapshots (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER REFERENCES runs(id),
  ts TEXT NOT NULL,
  component TEXT NOT NULL,           -- filter|side_brush|rolling_brush|mop|sensors|cleaning_tray|swivel_wheel
  life_remaining_hours REAL,
  life_remaining_pct REAL
);

CREATE TABLE IF NOT EXISTS lifetime_snapshots (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  total_area_m2 REAL,
  total_time_min REAL,
  total_count INTEGER,
  firmware TEXT,
  dock_firmware TEXT
);
