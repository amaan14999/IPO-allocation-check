#!/usr/bin/env python3
"""
KFintech IPO allotment poller
===========================================
Built for the live site's Material UI (MUI) DOM.

Flow (fully unattended, no captcha):
  1. Open https://ipostatus.kfintech.com/ in Chrome.
  2. Reload + check the IPO dropdown on a timer until a company whose name
     starts with the target IPO company name appears.
  3. Select it, type the PAN, click Submit.
  4. Read the result table:
       - "Allotted" value found  -> log it (and flag if > 0), then stop
       - no result table yet      -> allotment not out; keep polling
  Requirements:  pip install selenium   (Chrome installed; Selenium 4.6+)

Selector notes:
  - We anchor on SEMANTIC selectors (role=, stable ids, MuiXxx component
    classes). We deliberately AVOID the css-XXXXXX hash classes -- MUI
    regenerates those on every rebuild, so they are not stable.
  - The one selector still unconfirmed is SUBMIT_BUTTON (its HTML wasn't
    captured). It matches any button whose text contains "submit"; if the
    button reads Search/Check/Proceed instead, edit that line.
"""

import os
import sys
import time
from datetime import datetime
from dotenv import load_dotenv

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import (
    TimeoutException,
    NoSuchElementException,
    StaleElementReferenceException,
    ElementClickInterceptedException,
)

load_dotenv()

# ----------------------------- CONFIG ---------------------------------
URL = "https://ipostatus.kfintech.com/"
COMPANY_PREFIX = os.getenv(
    "COMPANY_PREFIX"
)  # matched case-insensitively at start of name
PAN = os.getenv("PAN")  # <-- PUT YOUR PAN HERE
POLL_INTERVAL = 300  # seconds between checks (5 min). Be gentle on the server.
MAX_POLLS = 288  # 288 * 5min ~= 24h, then give up
HEADLESS = False  # False = visible browser (headed); True = background (headless)

# --- Selectors (confirmed from the live MUI DOM, except SUBMIT_BUTTON) ---
DROPDOWN_TRIGGER = (By.CSS_SELECTOR, "div[role='combobox']")  # the Select box
DROPDOWN_OPTIONS = (
    By.CSS_SELECTOR,
    "ul[role='listbox'] li[role='option']",
)  # opened options
PAN_INPUT = (By.CSS_SELECTOR, "#outlined-start-adornment")  # PAN text field
RESULT_TABLE = (By.CSS_SELECTOR, "table.MuiTable-root")  # result table
STATUS_CHIP = (By.CSS_SELECTOR, ".MuiChip-label")  # "Allotted" chip
RESULT_CELLS = (By.CSS_SELECTOR, "td.MuiTableCell-root")  # label/value cells
# Confirmed: the Submit button carries the stable custom class 'content-button'.
SUBMIT_BUTTON = (By.CSS_SELECTOR, "button.content-button")
# ----------------------------------------------------------------------


def log(msg: str) -> None:
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def build_driver() -> webdriver.Chrome:
    opts = Options()
    if HEADLESS:
        opts.add_argument("--headless=new")
    opts.add_argument("--window-size=1200,900")
    opts.add_argument("--disable-blink-features=AutomationControlled")
    try:
        # Preferred: webdriver-manager downloads the driver matching your Chrome
        # and points Selenium straight at it, ignoring any stale driver on PATH.
        #   pip install webdriver-manager
        from selenium.webdriver.chrome.service import Service
        from webdriver_manager.chrome import ChromeDriverManager

        return webdriver.Chrome(
            service=Service(ChromeDriverManager().install()), options=opts
        )
    except ImportError:
        # Fallback: rely on Selenium's built-in manager. For this to work, remove
        # any stale chromedriver.exe from PATH (e.g. C:\Windows\chromedriver.exe).
        return webdriver.Chrome(options=opts)


def open_and_select_company(driver) -> bool:
    """Open the MUI Select and click the option starting with COMPANY_PREFIX.
    Returns True if selected, False if it's not in the list yet."""
    try:
        box = WebDriverWait(driver, 15).until(
            EC.element_to_be_clickable(DROPDOWN_TRIGGER)
        )
        box.click()
    except TimeoutException:
        log("Dropdown box not clickable -- check DROPDOWN_TRIGGER.")
        return False

    try:
        options = WebDriverWait(driver, 10).until(
            EC.presence_of_all_elements_located(DROPDOWN_OPTIONS)
        )
    except TimeoutException:
        log("No options rendered after opening the dropdown.")
        return False

    prefix = COMPANY_PREFIX.lower()
    for opt in options:
        try:
            if opt.text.strip().lower().startswith(prefix):
                log(f'Selecting "{opt.text.strip()}".')
                # Center the option in the list; sibling options can overlap the
                # click point, so fall back to a direct JS click if intercepted.
                driver.execute_script(
                    "arguments[0].scrollIntoView({block:'center'});", opt
                )
                time.sleep(0.2)
                try:
                    opt.click()
                except ElementClickInterceptedException:
                    driver.execute_script("arguments[0].click();", opt)
                return True
        except StaleElementReferenceException:
            continue

    # Not found -> close the dropdown so the next poll starts clean.
    ActionChains(driver).send_keys(Keys.ESCAPE).perform()
    return False


def _wait_menu_closed(driver) -> None:
    """After picking an option, wait for the MUI dropdown list + backdrop to
    disappear so they don't intercept the next interaction."""
    try:
        WebDriverWait(driver, 5).until(
            EC.invisibility_of_element_located((By.CSS_SELECTOR, "ul[role='listbox']"))
        )
    except TimeoutException:
        pass


def enter_pan(driver) -> None:
    _wait_menu_closed(driver)
    field = WebDriverWait(driver, 10).until(EC.presence_of_element_located(PAN_INPUT))
    driver.execute_script("arguments[0].scrollIntoView({block:'center'});", field)
    try:
        field.clear()
        field.click()
        field.send_keys(PAN)
    except Exception:
        # JS fallback that also fires the event React/MUI listens for.
        driver.execute_script(
            "const el=arguments[0], v=arguments[1];"
            "const set=Object.getOwnPropertyDescriptor("
            "window.HTMLInputElement.prototype,'value').set;"
            "set.call(el, v);"
            "el.dispatchEvent(new Event('input',{bubbles:true}));",
            field,
            PAN,
        )
    # Confirm the value actually landed.
    got = field.get_attribute("value")
    if (got or "").strip().upper() != PAN.strip().upper():
        log(f"WARNING: PAN field shows '{got}', expected '{PAN}'.")


def click_submit(driver) -> None:
    _wait_menu_closed(driver)
    btn = WebDriverWait(driver, 10).until(EC.presence_of_element_located(SUBMIT_BUTTON))
    driver.execute_script("arguments[0].scrollIntoView({block:'center'});", btn)
    try:
        WebDriverWait(driver, 5).until(
            EC.element_to_be_clickable(SUBMIT_BUTTON)
        ).click()
    except Exception:
        driver.execute_script("arguments[0].click();", btn)


def read_result(driver, timeout: int = 30):
    """Wait for the result table. Returns (status_text, {label: value}).
    Returns (None, {}) if no table appears (allotment likely not out yet)."""
    try:
        WebDriverWait(driver, timeout).until(
            EC.presence_of_element_located(RESULT_TABLE)
        )
    except TimeoutException:
        return None, {}

    time.sleep(0.5)  # let all rows render

    status = ""
    try:
        status = driver.find_element(*STATUS_CHIP).text.strip()
    except NoSuchElementException:
        pass

    data = {}
    for cell in driver.find_elements(*RESULT_CELLS):
        try:
            label = cell.find_element(By.TAG_NAME, "a").text.strip().rstrip(":").strip()
            value = cell.find_element(By.TAG_NAME, "b").text.strip()
            if label:
                data[label] = value
        except (NoSuchElementException, StaleElementReferenceException):
            continue
    return status, data


def to_int(value):
    if value is None:
        return None
    digits = value.replace(",", "").strip()
    return int(digits) if digits.isdigit() else None


def main() -> None:
    if not COMPANY_PREFIX:
        log(
            "COMPANY_PREFIX not set — export it or add to a .env file (no spaces around '=')."
        )
        sys.exit(1)

    if not PAN:
        log("PAN not set — export it or add to a .env file.")
        sys.exit(1)

    if PAN.strip().upper() == "ABCDE1234F":
        log("Set your real PAN in the PAN constant first.")
        sys.exit(1)

    driver = build_driver()
    try:
        for attempt in range(1, MAX_POLLS + 1):
            log(
                f"Poll #{attempt}: loading page, checking dropdown for "
                f'"{COMPANY_PREFIX}"...'
            )
            driver.get(URL)
            time.sleep(3)  # let the MUI app render

            if not open_and_select_company(driver):
                log(f'"{COMPANY_PREFIX}" not listed yet. Waiting {POLL_INTERVAL}s.')
                time.sleep(POLL_INTERVAL)
                continue

            enter_pan(driver)
            click_submit(driver)

            status, data = read_result(driver)
            if not data:
                log(
                    "IPO listed but no result table (allotment likely not "
                    f"finalized). Waiting {POLL_INTERVAL}s."
                )
                time.sleep(POLL_INTERVAL)
                continue

            qty = to_int(data.get("Allotted"))
            log(f"Result -> status chip: '{status}', row data: {data}")

            if qty is None:
                log(
                    "Result table present but no numeric 'Allotted' value found. "
                    "Check RESULT_CELLS / label spelling."
                )
                time.sleep(POLL_INTERVAL)
                continue

            name = data.get("Name", "")
            if qty > 0:
                log(f"ALLOTTED  |  {name}  |  {qty} shares  |  chip: '{status}'")
            else:
                log(f"NOT ALLOTTED  |  {name}  |  0 shares  |  chip: '{status}'")
            break  # definitive result -- done

        else:
            log("Gave up: reached MAX_POLLS without a definitive result.")

    except Exception as exc:
        import traceback

        log(f"ERROR: {type(exc).__name__}: {exc}")
        traceback.print_exc()
    finally:
        if not HEADLESS:
            input("\nPress Enter to close the browser...")
        driver.quit()


if __name__ == "__main__":
    main()
