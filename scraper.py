# scraper.py

import time
import random
import json
import re
import urllib.parse
import pickle
import snowflake.connector

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.common.action_chains import ActionChains
from webdriver_manager.chrome import ChromeDriverManager
from selenium.common.exceptions import NoSuchElementException

import config
from logger import logger, log_to_snowflake

# -----------------------------------------------------------------------------------
# Setup + Utility Functions
# -----------------------------------------------------------------------------------

def is_remind_me_title(driver):
    try:
        remind_me_element = driver.find_element(By.XPATH, '//span[text()="Remind Me"]')
        print("4")
        return remind_me_element is not None
    except NoSuchElementException:
        print("2")
        return False

def get_season_from_watch_overlay(driver):
    try:
        # Step 1: Click the "Episodes" button
        button = driver.find_element(By.CSS_SELECTOR, 'button[data-uia="control-episodes"][aria-label="Episodes"]')
        driver.execute_script("arguments[0].click();", button)
        time.sleep(2)

        # Step 2: Find the current season header
        header = driver.find_element(By.CSS_SELECTOR, 'h3[data-uia="selector-episode-header"]')
        label = header.text.strip()  # e.g., "Season 5"

        m = re.search(r'\d+', label)
        if m:
            season_num = int(m.group())
            #return season_num, label

        return label, label  # fallback if digits not found

    except Exception as e:
        print("failed...")
        logger.warning(f"Failed to extract season from watch overlay header: {e}")
        return None, None



#def setup_driver():
#    options = Options()
#    options.add_argument('--disable-blink-features=AutomationControlled')
#    driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=options)
#    return driver

def setup_driver():
    options = Options()
    options.add_argument('--disable-blink-features=AutomationControlled')
    service = Service("/usr/local/bin/chromedriver")
    driver = webdriver.Chrome(service=service, options=options)
    return driver



def load_cookies(driver):
    try:
        driver.get("https://www.netflix.com")
        with open("netflix_cookies.pkl", "rb") as file:
            cookies = pickle.load(file)
        for cookie in cookies:
            try:
                driver.add_cookie(cookie)
            except Exception:
                continue
        driver.get("https://www.netflix.com/browse")
        logger.info("Logged in using saved cookies.")
        time.sleep(10)
    except FileNotFoundError:
        logger.warning("No cookies found, opening manual login.")
        driver.get("https://www.netflix.com/login")
        time.sleep(40)
    except Exception as e:
        logger.error(f"Cookie loading failed: {e}")

    try:
        cookies = driver.get_cookies()
        with open("netflix_cookies.pkl", "wb") as file:
            pickle.dump(cookies, file)
        logger.info("Cookies saved.")
    except Exception as e:
        logger.warning(f"Failed to save cookies: {e}")

def connect_to_snowflake():
    return snowflake.connector.connect(
        user=config.SNOWFLAKE_USER,
        password=config.SNOWFLAKE_PASSWORD,
        account=config.SNOWFLAKE_ACCOUNT,
        warehouse=config.SNOWFLAKE_WAREHOUSE,
        database=config.SNOWFLAKE_DATABASE,
        schema=config.SNOWFLAKE_SCHEMA,
        role=config.SNOWFLAKE_ROLE
    )

def safe_text(elem):
    try:
        return elem.text.strip()
    except Exception:
        return None

def extract_season_number(text):
    if not text:
        return None, None
    m = re.search(r'\d+', text)
    if m:
        return int(m.group()), text.strip()
    return text.strip(), text.strip()

# -----------------------------------------------------------------------------------
# Validation and Insert Logic
# -----------------------------------------------------------------------------------

def is_valid_record(record):
    # Movie-specific exemption
    if record['TYPE'] == "Movie":
        required_fields = ['URL', 'RUN_TIME', 'GENRE', 'CAST', 'AGE_RATING', 'YEAR_RELEASED']
    else:
        required_fields = ['URL', 'NAME_OF_SHOW', 'SEASON', 'EPISODE', 'EPISODE_NAME',
                           'RUN_TIME', 'GENRE', 'CAST', 'AGE_RATING', 'YEAR_RELEASED']
    return all(record.get(k) for k in required_fields)

def insert_episode(cur, record):
    cur.execute(
        f"""
        INSERT INTO {config.ENRICHED_TABLE} (
            URL, NAME_OF_SHOW, SEASON, EPISODE, EPISODE_NAME,
            RUN_TIME, GENRE, CAST, AGE_RATING, YEAR_RELEASED, TYPE, AVAILABLE
        )
        SELECT %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
        WHERE NOT EXISTS (
            SELECT 1 FROM {config.ENRICHED_TABLE} WHERE URL = %s
        );
        """,
        (
            record['URL'],
            record.get('NAME_OF_SHOW'),
            record.get('SEASON'),
            record.get('EPISODE'),
            record.get('EPISODE_NAME'),
            record.get('RUN_TIME'),
            record.get('GENRE'),
            record.get('CAST'),
            record.get('AGE_RATING'),
            record.get('YEAR_RELEASED'),
            record.get('TYPE'),
            "TRUE",
            record['URL']
        ),
    )

def insert_unavailable_episode(cur, record):
    cur.execute(
        f"""
        INSERT INTO {config.ENRICHED_TABLE} (
            URL, NAME_OF_SHOW, GENRE, CAST, TYPE, AVAILABLE
        )
        SELECT %s, %s, %s, %s, %s, %s
        WHERE NOT EXISTS (
            SELECT 1 FROM {config.ENRICHED_TABLE} WHERE URL = %s
        );
        """,
        (
            record['URL'],
            record.get('NAME_OF_SHOW'),
            #record.get('SEASON'),
            #record.get('EPISODE'),
            #record.get('EPISODE_NAME'),
            #record.get('RUN_TIME'),
            record.get('GENRE'),
            record.get('CAST'),
            #record.get('AGE_RATING'),
            #record.get('YEAR_RELEASED'),
            record.get('TYPE'),
            "FALSE",
            record['URL']
        ),
    )        

def insert_failure(cur, record, reason):
    raw_json = json.dumps(record, default=str)
    cur.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {config.FAILURE_TABLE} (
            URL STRING,
            ERROR_REASON STRING,
            TIMESTAMP TIMESTAMP_LTZ,
            RAW_JSON VARIANT
        );
        """
    )
    cur.execute(
        f"""
        INSERT INTO {config.FAILURE_TABLE} (URL, ERROR_REASON, TIMESTAMP, RAW_JSON)
        VALUES (%s, %s, CURRENT_TIMESTAMP(), PARSE_JSON(%s));
        """,
        (record.get("URL"), reason, raw_json)
    )

# -----------------------------------------------------------------------------------
# Main Scrape Function
# -----------------------------------------------------------------------------------

def scrape_url(url, driver, cur):
    logger.info(f"Scraping: {url}")
    driver.get(url)
    time.sleep(random.uniform(*config.SLEEP_BETWEEN_SCRAPES))

    record = {
        "URL": None, "NAME_OF_SHOW": None, "SEASON": None, "EPISODE": None,
        "EPISODE_NAME": None, "RUN_TIME": None, "GENRE": None, "CAST": None,
        "AGE_RATING": None, "YEAR_RELEASED": None, "TYPE": None
        #"AVAILABLE": None
    }

    try:
        # === Metadata ===
        remind_me = None
        #print("1")
        try:
            #if(1<2):
            #    remind_me = True
            if is_remind_me_title(driver):
                remind_me = True    
            else:
                print("3")
                remind_me = False
        except:
            print("5")

        name_elem = driver.find_elements(By.CLASS_NAME, "about-header")
        name = name_elem[0].text.strip()[6:] if name_elem else None

        genre = None
        try:
            genre_tags = driver.find_elements(By.CSS_SELECTOR, 'div.previewModal--tags[data-uia="previewModal--tags-genre"] span.tag-item a')
            genre_list = [g.text.strip().rstrip(',') for g in genre_tags]
            genre = ', '.join(genre_list) if genre_list else None
        except:
            pass

        cast = None
        try:
            cast_tags = driver.find_elements(By.CSS_SELECTOR, 'div.previewModal--tags[data-uia="previewModal--tags-person"] span.tag-item a')
            cast_list = [c.text.strip().rstrip(',') for c in cast_tags]
            cast = ', '.join(cast_list) if cast_list else None
        except:
            pass

        age_rating, release_year = None, None
        try:
            title_root = driver.find_element(By.CSS_SELECTOR, 'div.previewModal--detailsMetadata-info')
            age_rating = title_root.find_element(By.CSS_SELECTOR, 'span.maturity-number').text.strip()
            year_text = title_root.find_element(By.CSS_SELECTOR, 'div.year').text.strip()
            release_year = int(year_text) if year_text.isdigit() else None
        except:
            pass

        # Detect if it's a show
        is_tv_series = False
        try:
            driver.find_element(By.CSS_SELECTOR, "h3.previewModal--section-header.episodeSelector-label.show-single-season")
            is_tv_series = True
        except:
            is_tv_series = False

        print(remind_me)

        record.update({
            "NAME_OF_SHOW": name,
            "GENRE": genre,
            "CAST": cast,
            "AGE_RATING": age_rating,
            "YEAR_RELEASED": release_year,
            "TYPE": "Show" if is_tv_series else "Movie"
            #"AVAILABLE": remind_me
        })
        if(remind_me):
            print("unavailable")
            record["URL"] = url
            insert_unavailable_episode(cur, record)

        if not is_tv_series:
            # Movie scraping
            try:
                record["RUN_TIME"] = safe_text(driver.find_element(By.CLASS_NAME, "duration"))
            except:
                pass
            record["URL"] = url
        else:
            # --- inside the "is_tv_series == True" branch of scrape_url ---
# record.update(...) already handled above

# Extract season info
            # season_text = None
            #try:
            #    season_text = driver.find_element(By.CSS_SELECTOR, 'button[data-uia="dropdown-toggle"]').text.strip()
            # except:
            #     try:
            #         season_text = driver.find_element(By.CSS_SELECTOR, 'div.episodeSelector-season-name').text.strip()
            #     except:
            #         pass

            # season, season_raw = extract_season_number(season_text)
            # if season is None and season_text:
            #     season = 1

            #record.update({"SEASON": season})

# Try to extract episode number and name from /watch/ page
            try:
                content_id = url.split("/title/")[1]
                watch_url = f"https://www.netflix.com/watch/{content_id}"
                driver.get(watch_url)
                time.sleep(random.uniform(10.0, 20.0))

                driver.execute_script("const v=document.querySelector('video');if(v)v.pause();")
                ActionChains(driver).move_by_offset(50, 50).perform()

                title_container = driver.find_element(By.CSS_SELECTOR, 'div[data-uia="video-title"]')
                spans = title_container.find_elements(By.TAG_NAME, "span")
                h4_elem = title_container.find_element(By.TAG_NAME, "h4")

                episode_raw = safe_text(spans[0]) if len(spans) > 0 else None
                episode_name = safe_text(spans[1]) if len(spans) > 1 else None
                episode = episode_raw[1:] if episode_raw and episode_raw.upper().startswith("E") else episode_raw

                run_time = None
                try:
                    total_seconds = driver.execute_script("const v=document.querySelector('video'); return v ? v.duration : null;")
                    if total_seconds:
                        mins = int(round(total_seconds / 60))
                        run_time = f"{mins}m"
                except:
                    pass

                season, season_raw = get_season_from_watch_overlay(driver)
                record.update({"SEASON": season})
                print(season)
                # season_text = None
                # try:
                #     season_text = driver.find_element(By.CSS_SELECTOR, 'button[data-uia="dropdown-toggle"]').text.strip()
                # except:
                #     try:
                #         season_text = driver.find_element(By.CSS_SELECTOR, 'div.episodeSelector-season-name').text.strip()
                #     except:
                #         pass

                # season, season_raw = extract_season_number(season_text)
                # if season is None and season_text:
                #     season = 1

                # record.update({"SEASON": season})

                record.update({
                    "EPISODE": episode,
                    "EPISODE_NAME": episode_name,
                    "RUN_TIME": run_time,
                    "URL": f"https://www.netflix.com/title/{content_id}"
                })

                if is_valid_record(record):
                    insert_episode(cur, record)
                    logger.info(f"Inserted main episode: {episode}")
                else:
                    insert_failure(cur, record, "Missing fields in main episode")
                    logger.warning(f"Incomplete main episode: {url}")

    # Now traverse the full season
                scrape_season_from_title(driver, cur, content_id, season, name, genre, cast, age_rating, release_year)

            except Exception as e:
                logger.warning(f"Could not load episode info from watch page: {e}")


            #pass  # will finish in Part 2

    except Exception as e:
        logger.error(f"Scraping failed for {url}: {e}")
        insert_failure(cur, {"URL": url}, f"Exception: {e}")
        return

    # Final validation and insert/fail
    record["URL"] = url
    if is_valid_record(record):
        insert_episode(cur, record)
        logger.info(f"Inserted: {url}")
    else:
        insert_failure(cur, record, "Missing required fields")
        logger.warning(f"Incomplete record for: {url}")

# -----------------------------------------------------------------------------------
# Episode Traversal for TV Shows
# -----------------------------------------------------------------------------------

def scrape_season_from_title(driver, cur, content_id, season_num, name, genre, cast, age_rating, release_year):
    title_url = f"https://www.netflix.com/title/{content_id}"
    driver.get(title_url)
    time.sleep(random.uniform(*config.SLEEP_BETWEEN_SCRAPES))

    try:
    # Only present if multiple seasons exist
        picker = driver.find_element(By.CSS_SELECTOR, 'button[data-uia="dropdown-toggle"]')
        current = picker.text.strip()

        if str(season_num) not in current:
            picker.click()
            time.sleep(1)
            print("deep in")
            # Now select the correct season from the dropdown
            #target = driver.find_element(By.XPATH, f'//span[contains(text(), "Season {season_num}")]')
            #target = driver.find_element(By.XPATH, f'//span[contains(text(), "{season_num}")]')
            #target = driver.find_element(By.XPATH, f'//div[contains(@class, "episodeSelector--option") and contains(text(), "{season_num}")]')
            target = driver.find_element(By.XPATH, f'//div[contains(@class, "episodeSelector--option") and contains(., "{season_num}")]')

            target.click()
            time.sleep(1)  # Give it time to switch
    except Exception as e:
        print("failed to click")
        logger.info(f"Season switch not needed or failed: {e}")
        


    try:
        expand_btn = driver.find_element(By.CSS_SELECTOR, 'button.section-expandButton')
        if expand_btn.is_displayed():
            driver.execute_script("arguments[0].click();", expand_btn)
            time.sleep(1.5)
    except:
        pass

    try:
        cards = driver.find_elements(By.CSS_SELECTOR, 'div.titleCardList--container.episode-item')
    except:
        logger.warning(f"No episode cards found for: {title_url}")
        return

    for card in cards:
        try:
            ep_num = safe_text(card.find_element(By.CLASS_NAME, 'titleCard-title_index'))
            ep_title = safe_text(card.find_element(By.CLASS_NAME, 'titleCard-title_text'))
            run_time = safe_text(card.find_element(By.CSS_SELECTOR, 'span.duration'))

            data_ctx = card.find_element(By.CSS_SELECTOR, '[data-ui-tracking-context]').get_attribute('data-ui-tracking-context')
            decoded = urllib.parse.unquote(data_ctx)
            json_ctx = json.loads(decoded)
            video_id = json_ctx.get('video_id') or json_ctx.get('supp_video_id')

            episode_url = f"https://www.netflix.com/title/{video_id}" if video_id else None

            record = {
                "URL": episode_url,
                "NAME_OF_SHOW": name,
                "SEASON": season_num,
                "EPISODE": ep_num,
                "EPISODE_NAME": ep_title,
                "RUN_TIME": run_time,
                "GENRE": genre,
                "CAST": cast,
                "AGE_RATING": age_rating,
                "YEAR_RELEASED": release_year,
                "TYPE": "Show"
            }

            if episode_url and is_valid_record(record):
                insert_episode(cur, record)
                logger.info(f"Inserted episode: S{season_num}E{ep_num}")
            else:
                insert_failure(cur, record, "Incomplete episode record")

        except Exception as err:
            logger.warning(f"Failed to scrape episode card: {err}")

