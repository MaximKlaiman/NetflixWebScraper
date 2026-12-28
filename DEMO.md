# Run the offline demo

This example exercises the existing Netflix metadata validation and Snowflake
SQL-writing functions without connecting to Netflix or Snowflake. All example
records, names, URLs, and destination table names are synthetic.

## Setup

Use Python 3.11 in a clean virtual environment:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python demo.py
```

On Windows, activate with `.venv\\Scripts\\activate` instead. Installing the
pinned dependencies requires package access; running the demo itself requires
no network, credentials, ChromeDriver, or browser session. Do not create or copy
an actual .env or cookie file for the demo.

## What it demonstrates

- Movie and television episode metadata validation.
- The existing parameterized SQL insert paths for complete records and
  unavailable titles.
- The existing failure-table path for incomplete records.
- Separation of example data from production configuration.

The mock database cursor records calls rather than running SQL. The demo prints
four record outcomes and five captured SQL operations. It does not test live
page extraction, SQL execution, or actual database deduplication.

Production execution remains unchanged. `Main.py` is still the original
entry point and requires authorized Snowflake configuration and a local
Netflix session. The offline example is separate and does not alter it.

## Run unit tests

```sh
python3 -m unittest discover -s tests -v
```

The unit tests use Python's standard library and replace the scraper's external
browser, database, configuration, and logging dependencies. They exercise the
real validation, parsing, and SQL-building helpers without network access,
credentials, or third-party packages. They verify the SQL text and bound
parameters, not live Snowflake behavior or Netflix page extraction.
