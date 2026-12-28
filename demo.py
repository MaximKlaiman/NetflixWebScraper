"""Demonstrate existing enrichment and SQL-writing logic using synthetic data."""

import importlib
import json
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch


SAMPLE_PATH = Path(__file__).resolve().parent / "examples" / "sample_records.json"


def main():
    samples = json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))

    # Replace production configuration and logging before importing scraper.
    # The real config.py and logger.py are never loaded by this demo.
    demo_config = ModuleType("config")
    demo_config.ENRICHED_TABLE = "DEMO_ENRICHED_TITLES"
    demo_config.FAILURE_TABLE = "DEMO_ENRICHMENT_FAILURES"
    demo_logger = ModuleType("logger")
    demo_logger.logger = Mock()
    demo_logger.log_to_snowflake = Mock()

    cursor = Mock(name="offline_cursor")
    with patch.dict(sys.modules, {"config": demo_config, "logger": demo_logger}):
        scraper = importlib.import_module("scraper")

        print("Offline metadata enrichment demonstration")
        print("Synthetic records only; no browser or database connection.\n")
        for sample in samples:
            record = sample["record"]
            if not sample["available"]:
                scraper.insert_unavailable_episode(cursor, record)
                outcome = "unavailable"
            elif scraper.is_valid_record(record):
                scraper.insert_episode(cursor, record)
                outcome = "validated"
            else:
                scraper.insert_failure(cursor, record, "Missing required fields")
                outcome = "validation failed"
            print(f"{sample['label']}: {outcome}")

    print("\nCaptured SQL operations (not executed):")
    for index, call in enumerate(cursor.execute.call_args_list, start=1):
        sql = call.args[0]
        params = call.args[1] if len(call.args) > 1 else ()
        operation = " ".join(sql.strip().split()[:3])
        print(f"  {index}. {operation} ({len(params)} bound parameters)")
    print(f"\n{len(samples)} synthetic records processed; "
          f"{cursor.execute.call_count} SQL calls intercepted.")


if __name__ == "__main__":
    main()
