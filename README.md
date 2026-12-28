# Netflix Metadata Enrichment Pipeline

Python-based data ingestion and enrichment pipeline built during my engineering work at **Crosswalk+**, a streaming media analytics company. It transforms Netflix content URLs into structured movie and episode metadata for downstream clickstream analysis in Snowflake.

**Stack:** Python · Selenium · Snowflake · SQL · ChromeDriver · unittest

## Problem

Streaming clickstream records identify the content a viewer visited through URLs, but those URLs alone are not sufficient for title-level analysis. Analysts need structured metadata such as the show or movie name, season, episode, runtime, genre, cast, rating, and release year.

I built this pipeline to collect and validate that metadata, link it to content URLs, and store the resulting mappings in Snowflake. In the broader Crosswalk+ enrichment work, the title metadata was used to match **54M+ Netflix URL visits** to content metadata. That figure describes downstream clickstream visits, not unique titles scraped by this repository.

## Architecture

```mermaid
flowchart TD
    A["Snowflake: cleaned content URLs"] --> B["Batch controller"]
    B --> C["Selenium browser session"]
    C --> D["Movie or TV metadata extraction"]
    D --> E["Record validation"]
    D --> F["Unavailable title detection"]
    E -->|Complete| G["Snowflake: enriched URL mappings"]
    E -->|Incomplete| H["Snowflake: failure records"]
    F --> G
    B -.-> I["Local and Snowflake logging"]
    D -.-> I
```

The diagram illustrates the main data paths. The scraper also traverses episode cards within a selected season to associate additional episode URLs with their metadata.

### Engineering decisions

| Challenge | Implementation |
|---|---|
| URLs already processed | Select URL batches from Snowflake that are absent from the enriched mapping table; guard inserts with a SQL `NOT EXISTS` condition. |
| Different movie and TV layouts | Extract shared title-level details and use separate movie and episode handling, including season traversal. |
| Incomplete or unavailable content | Validate required fields by content type, retain unavailable-title records, and store incomplete records with a failure reason and raw JSON. |
| Long-running browser jobs | Use configurable batch limits, pauses, periodic browser restarts, and cross-platform sleep prevention. |
| Operational visibility | Write rotating local logs and batch-level events to Snowflake. |
| Credential separation | Read Snowflake configuration from environment variables; keep authentication material local and untracked in the cleaned working tree. |

## Run the offline demo

The demo uses the existing validation and SQL-writing functions with synthetic data and a mock database cursor. It does not connect to Netflix or Snowflake, use a real browser, or require credentials.

With Python 3.11:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python demo.py
```

On Windows, activate the virtual environment with `.venv\Scripts\activate` instead of the `source` command.

Example output (abridged):

```text
Complete movie: validated
Complete television episode: validated
Incomplete television episode: validation failed
Unavailable title: unavailable

4 synthetic records processed; 5 SQL calls intercepted.
```

Example synthetic episode metadata:

```json
{
  "URL": "https://example.invalid/title/episode-001",
  "NAME_OF_SHOW": "Harbor Signals",
  "SEASON": "Season 2",
  "EPISODE": "3",
  "EPISODE_NAME": "A New Frequency",
  "RUN_TIME": "44m",
  "GENRE": "Drama",
  "YEAR_RELEASED": 2025,
  "TYPE": "Show"
}
```

This is an abbreviated example; the complete fixture includes cast and age rating. See [sample records](examples/sample_records.json) and [demo instructions](DEMO.md).

## Automated tests

Run the unit tests using only the Python standard library:

```bash
python3 -m unittest discover -s tests -v
```

The suite contains **12 unit tests** covering text extraction, season parsing, movie and episode validation, parameterized inserts, duplicate guards, unavailable records, and failure payloads. All 12 passed in an isolated local run without third-party packages. Database and browser dependencies are mocked. The tests verify application logic and generated SQL, not live page scraping or actual Snowflake execution.

## Repository layout

```text
Main.py                       Batch orchestration and session lifecycle
scraper.py                    Metadata extraction, validation, SQL writes
config.py                     Environment and batch configuration
logger.py                     Rotating file and Snowflake logging
requirements.txt              Pinned Python dependencies
.env.example                  Blank configuration template
demo.py                       Offline demonstration using real helpers
examples/sample_records.json  Synthetic movie and episode records
tests/test_scraper.py         Offline unit tests
DEMO.md                       Demo and test instructions
```

## Original runtime

`Main.py` remains the original authenticated pipeline entry point. Live execution requires authorized access to the appropriate Snowflake databases, tables and cleaned URL inputs; an authorized Netflix session; and a compatible local ChromeDriver (the existing scraper is configured for `/usr/local/bin/chromedriver`). The repository does not provision the company's infrastructure or provide credentials.

For portfolio review, use the offline demo and tests rather than running the live pipeline. The demo demonstrates data validation and SQL construction, not actual browser extraction, database deduplication, or production-scale throughput. Never commit live credentials or browser session files.

## Author

**Maxim Klaiman** · Computer Science & Business Administration, University of Southern California

Built as part of my engineering work at Crosswalk+.
