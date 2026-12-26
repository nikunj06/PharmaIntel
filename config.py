"""Central assumptions. All are synthetic and configurable."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# Override to keep databases outside a synced folder such as OneDrive.
DATA_DIR = Path(os.getenv("PHARMAINTEL_DATA_DIR", ROOT / "data"))
DB_PATH = DATA_DIR / "pharmaintel.db"
SIM_DB_PATH = DATA_DIR / "simulation.db"  # latent demand only

SEED = 42
MODES = {
    "dev": {"products": 30, "history_days": 120, "eval_days": 60},
    "full": {"products": 500, "history_days": 365, "eval_days": 365},
}
SUPPLIERS = 5
LEAD_TIME_DAYS = (1, 3)

# Daily cap = multiplier x mean daily historical purchase spend.
BUDGET_MULTIPLIER = 1.0
BUDGET_SENSITIVITY = (0.8, 1.25)

# Declared before evaluation: max fill-rate drop vs the best baseline,
# for all products and for essential products (percentage points).
MAX_FILL_RATE_DROP_PP = 0.5
