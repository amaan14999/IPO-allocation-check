"""MUFG Intime (formerly Link Intime) IPO allotment registrar backend.

Live URL: https://in.mpms.mufg.com/Initial_Offer/public-issues.html
"""

from __future__ import annotations

import time
from typing import Dict, List, Optional, Tuple

from selenium.common.exceptions import (
    NoAlertPresentException,
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select, WebDriverWait

from .base import AllotmentRecord, BaseRegistrar, PollResult, find_field_ci, to_int


def parse_mufg_table_rows(
    header_text: str,
    rows_cells: List[List[str]],
) -> AllotmentRecord:
    """Parse extracted text rows from a single MUFG `#tbl_DetSec table` into an AllotmentRecord.

    Expected row layout from live MUFG DOM:
      - Header (`th`): e.g. "Application Details - Retail"
      - Row 1 (2 cells): ["Sole / 1st Applicant", "<NAME>"]
      - Row 2 (4 cells): ["Securities applied", "<N>", "Cut off Price", "<P>"]
      - Row 3 (4 cells): ["Securities Allotted", "<M>", "Amount Adjusted", "<A>"]
      - Footer (1 cell): ["*Application bidded but amount not blocked"]
    """
    data: Dict[str, str] = {}
    notes: List[str] = []

    category = header_text.strip()
    if " - " in category:
        category = category.split(" - ", 1)[1].strip()

    for cells in rows_cells:
        if not cells:
            continue
        if len(cells) == 1:
            text = cells[0].strip()
            if text:
                notes.append(text)
            continue

        # Label/value pairs appear side-by-side (2 cells or 4 cells per row).
        i = 0
        while i + 1 < len(cells):
            label = cells[i].strip().rstrip(":").strip()
            value = cells[i + 1].strip()
            if label:
                data[label] = value
            i += 2

    allotted = to_int(
        find_field_ci(data, "Securities Allotted", "Shares Allotted", "Allotted")
    )
    applied = to_int(
        find_field_ci(data, "Securities applied", "Shares Applied", "Applied")
    )
    name = (
        find_field_ci(
            data, "Sole / 1st Applicant", "Applicant Name", "Name"
        )
        or ""
    )

    return AllotmentRecord(
        applicant_name=name,
        allotted=allotted,
        applied=applied,
        category=category,
        note="; ".join(notes),
        raw_data=data,
    )


class MUFGRegistrar(BaseRegistrar):
    """Poller for MUFG Intime's IPO Public Issues status portal.

    Confirmed live DOM selectors (https://in.mpms.mufg.com/Initial_Offer/public-issues.html):
      - Company dropdown : select#ddlCompany (options populated via AJAX; placeholder value="0")
      - PAN radio button : input#349 (name="gender", checked by default)
      - PAN text input   : input#txtStat (maxlength=10, placeholder="Enter PAN")
      - Submit button    : input#btnsearc (value="Submit", onclick="CALLPANSERCH()")
      - Result container : div#tbl_DetSec containing one or more <table> elements
      - Not-found modal  : jQuery UI .ui-dialog with label#lblMessage ("No Record Found!!")
                           and dismiss button .ui-dialog-buttonset button.showcss
    """

    key = "mufg"
    name = "MUFG Intime"
    url = "https://in.mpms.mufg.com/Initial_Offer/public-issues.html"

    # --- Selectors (confirmed from the live DOM) ---
    COMPANY_SELECT = (By.ID, "ddlCompany")
    PAN_RADIO = (By.ID, "349")
    PAN_RADIO_FALLBACK = (
        By.XPATH,
        "//label[contains(@class,'radio-inline') and normalize-space(.)='PAN']/input[@type='radio']",
    )
    PAN_INPUT = (By.ID, "txtStat")
    SUBMIT_BUTTON = (By.ID, "btnsearc")
    RESULT_TABLES = (By.CSS_SELECTOR, "#tbl_DetSec table")
    DIALOG_CONTAINER = (By.CSS_SELECTOR, ".ui-dialog[role='dialog']")
    DIALOG_MESSAGE = (By.ID, "lblMessage")
    DIALOG_OK_BUTTON = (By.CSS_SELECTOR, ".ui-dialog-buttonset button")

    def _has_visible_captcha(self, driver) -> bool:
        """Detect if MUFG is displaying an interactive CAPTCHA challenge.

        We never solve or bypass CAPTCHAs; if one appears visibly, report it so
        the user can handle it manually.
        """
        captcha_selectors = [
            "input[id*='captcha' i]",
            "input[name*='captcha' i]",
            "input[placeholder*='captcha' i]",
            "iframe[src*='recaptcha' i]",
            "iframe[src*='hcaptcha' i]",
            "iframe[src*='turnstile' i]",
        ]
        for selector in captcha_selectors:
            try:
                for el in driver.find_elements(By.CSS_SELECTOR, selector):
                    if el.is_displayed():
                        return True
            except Exception:
                continue
        return False

    def select_company(self, driver, company_prefix: str) -> Optional[str]:
        """Wait for #ddlCompany options to load via AJAX and select matching prefix."""
        try:
            WebDriverWait(driver, 15).until(
                EC.presence_of_element_located(self.COMPANY_SELECT)
            )
        except TimeoutException:
            self.log("[MUFG] Company dropdown (#ddlCompany) not found on page.")
            return None

        # Options are populated asynchronously via IPO.aspx/GetDetails.
        # Wait up to 12s for at least one real company (value != "0") to appear.
        try:
            WebDriverWait(driver, 12).until(
                lambda d: any(
                    (opt.get_attribute("value") or "").strip() not in ("", "0")
                    for opt in d.find_element(*self.COMPANY_SELECT).find_elements(
                        By.TAG_NAME, "option"
                    )
                )
            )
        except TimeoutException:
            self.log(
                "[MUFG] Company dropdown loaded with no active IPOs (only placeholder)."
            )
            return None

        select_el = driver.find_element(*self.COMPANY_SELECT)
        select = Select(select_el)
        prefix = company_prefix.strip().lower()

        for opt in select.options:
            try:
                val = (opt.get_attribute("value") or "").strip()
                text = opt.text.strip()
                if val in ("", "0"):
                    continue
                if text.lower().startswith(prefix):
                    self.log(f'[MUFG] Selecting "{text}" (value={val}).')
                    select.select_by_value(val)
                    # Give the onchange AJAX (GetDetails_CLT) a moment to complete.
                    time.sleep(1.5)
                    return text
            except StaleElementReferenceException:
                continue

        return None

    def ensure_pan_mode(self, driver) -> None:
        """Ensure the PAN radio button is selected (it is checked by default)."""
        radio = None
        for locator in (self.PAN_RADIO, self.PAN_RADIO_FALLBACK):
            try:
                radio = driver.find_element(*locator)
                break
            except NoSuchElementException:
                continue

        if radio is None:
            self.log("[MUFG] WARNING: PAN radio button not found; continuing.")
            return

        if not radio.is_selected():
            try:
                radio.click()
            except Exception:
                driver.execute_script("arguments[0].click();", radio)
            time.sleep(0.3)

    def enter_pan(self, driver, pan: str) -> None:
        field = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located(self.PAN_INPUT)
        )
        driver.execute_script(
            "arguments[0].scrollIntoView({block:'center'});", field
        )
        clean_pan = pan.strip().upper()
        try:
            field.clear()
            field.click()
            field.send_keys(clean_pan)
        except Exception:
            driver.execute_script(
                "arguments[0].value = arguments[1];"
                "arguments[0].dispatchEvent(new Event('input', {bubbles: true}));"
                "arguments[0].dispatchEvent(new Event('change', {bubbles: true}));",
                field,
                clean_pan,
            )
        got = field.get_attribute("value")
        if (got or "").strip().upper() != clean_pan:
            self.log(
                f"[MUFG] WARNING: PAN field shows '{got}', expected '{clean_pan}'."
            )

    def click_submit(self, driver) -> None:
        btn = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located(self.SUBMIT_BUTTON)
        )
        driver.execute_script("arguments[0].scrollIntoView({block:'center'});", btn)
        try:
            WebDriverWait(driver, 5).until(
                EC.element_to_be_clickable(self.SUBMIT_BUTTON)
            ).click()
        except Exception:
            driver.execute_script("arguments[0].click();", btn)

    def _dismiss_dialog(self, driver) -> None:
        """Close the jQuery UI alert dialog if visible."""
        try:
            for btn in driver.find_elements(*self.DIALOG_OK_BUTTON):
                if btn.is_displayed():
                    try:
                        btn.click()
                    except Exception:
                        driver.execute_script("arguments[0].click();", btn)
                    return
        except Exception:
            pass

    def _visible_dialog_message(self, driver) -> Optional[str]:
        """Return the jQuery UI dialog message text if the dialog is currently visible."""
        try:
            dialogs = driver.find_elements(*self.DIALOG_CONTAINER)
            for dlg in dialogs:
                if dlg.is_displayed():
                    try:
                        msg = dlg.find_element(*self.DIALOG_MESSAGE).text.strip()
                        if msg:
                            return msg
                    except NoSuchElementException:
                        text = dlg.text.strip()
                        if text:
                            return text
        except StaleElementReferenceException:
            return None
        return None

    def read_result(
        self, driver, timeout: int = 30
    ) -> Tuple[List[AllotmentRecord], str]:
        """Wait for either #tbl_DetSec result table(s) or a jQuery UI / JS alert.

        Returns (records, message).
        """

        def _outcome_ready(d):
            # 1. Native browser alert (defensive check)
            try:
                alert = d.switch_to.alert
                text = alert.text.strip()
                alert.accept()
                return ("alert", text)
            except NoAlertPresentException:
                pass

            # 2. Result tables inside #tbl_DetSec
            tables = d.find_elements(*self.RESULT_TABLES)
            if tables:
                return ("tables", tables)

            # 3. jQuery UI modal dialog (e.g. "No Record Found!!")
            msg = self._visible_dialog_message(d)
            if msg:
                return ("dialog", msg)

            return False

        try:
            kind, payload = WebDriverWait(driver, timeout).until(_outcome_ready)
        except TimeoutException:
            return [], "Timed out waiting for MUFG response."

        if kind == "alert":
            return [], str(payload)

        if kind == "dialog":
            self._dismiss_dialog(driver)
            return [], str(payload)

        # kind == "tables"
        time.sleep(0.3)  # let all rows finish rendering
        tables = driver.find_elements(*self.RESULT_TABLES)
        records: List[AllotmentRecord] = []

        for table in tables:
            try:
                header_text = ""
                try:
                    header_text = table.find_element(
                        By.CSS_SELECTOR, "tr.heading_table th"
                    ).text.strip()
                except NoSuchElementException:
                    pass

                rows_cells: List[List[str]] = []
                for tr in table.find_elements(By.TAG_NAME, "tr"):
                    tds = tr.find_elements(By.TAG_NAME, "td")
                    if tds:
                        rows_cells.append([td.text.strip() for td in tds])

                record = parse_mufg_table_rows(header_text, rows_cells)
                if record.raw_data or record.note:
                    records.append(record)
            except StaleElementReferenceException:
                continue

        return records, ""

    def check_allotment(
        self, driver, company_prefix: str, pan: str
    ) -> PollResult:
        driver.get(self.url)
        time.sleep(2)  # let initial scripts & AJAX fire

        if self._has_visible_captcha(driver):
            return PollResult(
                registrar=self.name,
                company_found=False,
                captcha_detected=True,
                message=(
                    "A visible CAPTCHA challenge was detected on MUFG Intime. "
                    "Automated polling cannot bypass CAPTCHAs."
                ),
            )

        matched = self.select_company(driver, company_prefix)
        if not matched:
            return PollResult(
                registrar=self.name,
                company_found=False,
                message=f'"{company_prefix}" not listed yet on {self.name}.',
            )

        if self._has_visible_captcha(driver):
            return PollResult(
                registrar=self.name,
                company_found=True,
                matched_company=matched,
                captcha_detected=True,
                message=(
                    "A visible CAPTCHA challenge appeared after selecting the company "
                    "on MUFG Intime. Automated polling cannot bypass CAPTCHAs."
                ),
            )

        self.ensure_pan_mode(driver)
        self.enter_pan(driver, pan)
        self.click_submit(driver)

        records, message = self.read_result(driver)
        if not records:
            detail = (
                f'MUFG message: "{message}"'
                if message
                else "IPO listed but no result table returned."
            )
            return PollResult(
                registrar=self.name,
                company_found=True,
                matched_company=matched,
                message=detail,
            )

        return PollResult(
            registrar=self.name,
            company_found=True,
            matched_company=matched,
            records=records,
        )
