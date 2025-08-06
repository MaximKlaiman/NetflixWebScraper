# logger.py

import logging
from logging.handlers import RotatingFileHandler
from datetime import datetime
import config
import snowflake.connector

# Setup logger object
logger = logging.getLogger("netflix_scraper")
logger.setLevel(getattr(logging, config.LOG_LEVEL.upper()))

# Console handler
console_handler = logging.StreamHandler()
console_handler.setLevel(logging.INFO)
console_format = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
console_handler.setFormatter(console_format)

# File handler (rotating log file)
file_handler = RotatingFileHandler(
    config.LOG_FILE_PATH, maxBytes=1_000_000, backupCount=3
)
file_handler.setLevel(logging.INFO)
file_handler.setFormatter(console_format)

logger.addHandler(console_handler)
logger.addHandler(file_handler)

def log_to_snowflake(level: str, message: str):
    try:
        conn = snowflake.connector.connect(
            user=config.SNOWFLAKE_USER,
            password=config.SNOWFLAKE_PASSWORD,
            account=config.SNOWFLAKE_ACCOUNT,
            warehouse=config.SNOWFLAKE_WAREHOUSE,
            database=config.SNOWFLAKE_DATABASE,
            schema=config.SNOWFLAKE_SCHEMA,
            role=config.SNOWFLAKE_ROLE
        )
        cur = conn.cursor()
        cur.execute(f"""
            CREATE TABLE IF NOT EXISTS {config.LOG_TABLE} (
                TIMESTAMP TIMESTAMP_LTZ,
                LEVEL STRING,
                MESSAGE STRING
            )
        """)
        cur.execute(f"""
            INSERT INTO {config.LOG_TABLE} (TIMESTAMP, LEVEL, MESSAGE)
            VALUES (%s, %s, %s)
        """, (datetime.now(), level.upper(), message))
        cur.close()
        conn.close()
    except Exception as e:
        logger.warning("Failed to log to Snowflake: %s", e)
