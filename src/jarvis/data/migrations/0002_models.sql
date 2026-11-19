-- 0002_models: installed models and their benchmarks (docs/10 §3 "Models", Phase 3).

CREATE TABLE models (
  id              TEXT PRIMARY KEY,
  provider        TEXT NOT NULL,
  name            TEXT NOT NULL,
  catalog_id      TEXT,
  size_bytes      INTEGER,
  ram_required_mb INTEGER,
  license         TEXT,
  profile         TEXT,
  installed_at    TEXT,
  last_used_at    TEXT,
  benchmark_json  TEXT,
  UNIQUE (provider, name)
);
