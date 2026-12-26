import config
from src.database import SIM_SCHEMA, initialise

initialise(config.DB_PATH)
initialise(config.SIM_DB_PATH, SIM_SCHEMA)
print(f"Ready: {config.DB_PATH}\nReady: {config.SIM_DB_PATH}")
