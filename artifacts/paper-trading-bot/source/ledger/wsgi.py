"""Gunicorn entry point. Production launcher explicitly selects PostgreSQL."""
import os
from pathlib import Path

import dashboard
import setup_paper

HERE = Path(__file__).resolve().parent
db_path = os.environ.get("LEDGER_DB", str(HERE / "data" / "ledger.db"))
notes_dir = os.environ.get("NOTES_DIR", str(HERE / "research_notes"))
heartbeat_path = os.environ.get("HEARTBEAT", str(HERE / "data" / "heartbeat.json"))
if not os.environ.get("DASH_SECRET"):
    os.environ["DASH_SECRET"] = os.environ.get("SESSION_SECRET", "")

if os.environ.get("LEDGER_BACKEND", "sqlite") == "sqlite":
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
conn = setup_paper.init_db(db_path)
if getattr(conn, "backend", None) == "postgres" and not conn.execute("SELECT 1 FROM accounts LIMIT 1").fetchone():
    conn.close()
    raise RuntimeError("No PostgreSQL accounts found; include the verified development data when publishing")
conn.close()
app = dashboard.create_app(db_path, notes_dir, heartbeat_path,
                           backup_dir=os.environ.get("BACKUP_DIR"))
