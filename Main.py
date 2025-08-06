import pickle
import time
import random
import ctypes
import subprocess
import platform

from scraper import (
    setup_driver,
    load_cookies,
    connect_to_snowflake,
    scrape_url
)
from logger import logger, log_to_snowflake
import config

# ------------------------------------------------------------
# Sleep Prevention (Cross-platform)
# ------------------------------------------------------------

def prevent_sleep_mac():
    """Prevent Mac from sleeping using 'caffeinate'."""
    try:
        proc = subprocess.Popen(["caffeinate"])
        logger.info("Sleep prevention activated on macOS.")
        return proc
    except Exception as e:
        logger.warning(f"Failed to prevent sleep on macOS: {e}")
        return None

def prevent_sleep_windows():
    """Keep screen awake on Windows during long-running script."""
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000002)
        logger.info("Screen sleep prevention activated on Windows.")
    except Exception as e:
        logger.warning(f"Failed to prevent sleep on Windows: {e}")

# ------------------------------------------------------------
# Load unscraped URLs from Snowflake
# ------------------------------------------------------------

def load_unscraped_urls(cur, limit=500):
    """Fetch unscraped Netflix watch URLs from cleaned table."""
    cur.execute(f"""
        SELECT URL
        FROM {config.CLEANED_URL_TABLE}
        WHERE URL NOT IN (SELECT URL FROM {config.ENRICHED_TABLE})
        LIMIT {limit} OFFSET 200;
    """)
    return [row[0] for row in cur.fetchall()]

# ------------------------------------------------------------
# Main Scraper Logic
# ------------------------------------------------------------

def main():
    logger.info("=== Netflix Scraper Started ===")

    # Platform-specific sleep prevention
    sleep_preventer = None
    if platform.system() == "Darwin":
        sleep_preventer = prevent_sleep_mac()
    elif platform.system() == "Windows":
        prevent_sleep_windows()

    try:
        conn = connect_to_snowflake()
        cur = conn.cursor()
    except Exception as e:
        logger.error(f"Could not connect to Snowflake: {e}")
        return

    try:
        urls = load_unscraped_urls(cur, config.MAX_BATCH_SIZE)
        logger.info(f"Loaded {len(urls)} unscraped URLs")
        log_to_snowflake("INFO", f"Batch start: {len(urls)} URLs")

        scrape_count = 0
        driver = setup_driver()
        load_cookies(driver)

        for i, url in enumerate(urls, start=1):
            if i > 1 and i % config.RESTART_DRIVER_EVERY == 0:
                logger.info("Restarting driver to avoid session degradation...")
                driver.quit()
                driver = setup_driver()
                load_cookies(driver)

            try:
                scrape_url(url, driver, cur)
                conn.commit()
            except Exception as scrape_err:
                logger.error(f"Scraping failed for {url}: {scrape_err}")
                log_to_snowflake("ERROR", f"Scrape failed for {url}: {scrape_err}")

            scrape_count += 1
            time.sleep(random.uniform(*config.SLEEP_BETWEEN_SCRAPES))

            if scrape_count % config.SLEEP_EVERY_N_SCRAPES == 0:
                cooldown = random.uniform(*config.SLEEP_COOLDOWN)
                logger.info(f"Cooling down for {cooldown:.1f} seconds...")
                time.sleep(cooldown)

        logger.info("Scraping loop complete.")
        log_to_snowflake("INFO", f"Batch complete: {scrape_count} URLs scraped")

    except Exception as e:
        logger.error(f"Critical error in main loop: {e}")
        log_to_snowflake("ERROR", f"Main loop failed: {e}")

    finally:
        try:
            driver.quit()
        except:
            pass
        try:
            cur.close()
            conn.close()
        except:
            pass

        if sleep_preventer:
            sleep_preventer.terminate()
            logger.info("Sleep prevention deactivated.")

        logger.info("=== Netflix Scraper Finished ===")

# ------------------------------------------------------------
# Entry point
# ------------------------------------------------------------

if __name__ == "__main__":
    #Uncomment for initial manual login and cookie save
    #driver = setup_driver()
    #driver.get("https://www.netflix.com/login")
    #time.sleep(40)
    #pickle.dump(driver.get_cookies(), open("netflix_cookies.pkl", "wb"))
    main()
