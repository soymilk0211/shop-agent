"""Reset the demo to its seed state (for recordings): deletes the SQLite DB, the leads CSV and the demo
inventory/orders CSVs, then re-seeds. Only touches SHOP_DB, SHEET_CSV_PATH and <data dir>/<profile>/{inventory,orders}.csv.
Usage: python scripts/demo_reset.py [shop|clinic|tea]   (default: SHOP_PROFILE or shop)"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shop_agent.config import env, load_dotenv  # noqa: E402

load_dotenv()
if len(sys.argv) > 1:
    os.environ["SHOP_PROFILE"] = sys.argv[1]
from shop_agent import profiles  # noqa: E402
from shop_agent.main import create_app  # noqa: E402

db_path = Path(env("SHOP_DB", "./data/shop.db"))
sheet = Path(env("SHEET_CSV_PATH") or db_path.parent / "leads.csv")
data = Path(env("DATA_DIR") or db_path.parent)
gone = [db_path, Path(f"{db_path}-wal"), Path(f"{db_path}-shm"), sheet]
gone += [data / n / f for n in profiles.NAMES for f in ("inventory.csv", "orders.csv")]
for p in gone:
    p.unlink(missing_ok=True)
app = create_app(str(db_path))
print(f"reset: profile={profiles.active(app.state.db)}, {db_path} (seeded), demo CSVs under {data}/ re-created")
