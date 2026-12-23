"""KFintech IPO allotment registrar backend (https://ipostatus.kfintech.com/)."""

from __future__ import annotations

import time
from typing import Dict, Optional, Tuple

from selenium.common.exceptions import (
    ElementClickInterceptedException,
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
)
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from .base import AllotmentRecord, BaseRegistrar, PollResult, find_field_ci, to_int


class KFinRegistrar(BaseRegistrar):
    """Poller for KFintech's Material UI (MUI) IPO status portal.

    Selector notes:
      - Anchored on semantic selectors (role=, stable ids, MuiXxx component
        classes). Deliberately avoids generated css-XXXXXX hash classes.
    """

    key = "kfin"
    name = "KFintech"
    url = "https://ipostatus.kfintech.com/"

    # --- Selectors (confirmed from the live MUI DOM) ---
    DROPDOWN_TRIGGER = (By.CSS_SELECTOR, "div[role='combobox']")
    DROPDOWN_OPTIONS = (By.CSS_SELECTOR, "ul[role='listbox'] li[role='option']")
    PAN_INPUT = (By.CSS_SELECTOR, "#outlined-start-adornment")
    RESULT_TABLE = (By.CSS_SELECTOR, "table.MuiTable-root")
    STATUS_CHIP = (By.CSS_SELECTOR, ".MuiChip-label")
    RESULT_CELLS = (By.CSS_SELECTOR, "td.MuiTableCell-root")
    SUBMIT_BUTTON = (By.CSS_SELECTOR, "button.content-button")

    def open_and_select_company(self, driver, company_prefix: str) -> Optional[str]:
        """Open the MUI Select and click the option starting with company_prefix.

        Returns the matched option text if selected, or None if not listed yet.
        """
        try:
            box = WebDriverWait(driver, 15).until(
                EC.element_to_be_clickable(self.DROPDOWN_TRIGGER)
            )
            box.click()
        except TimeoutException:
            self.log("[KFin] Dropdown box not clickable -- check DROPDOWN_TRIGGER.")
            return None

        try:
            options = WebDriverWait(driver, 10).until(
                EC.presence_of_all_elements_located(self.DROPDOWN_OPTIONS)
            )
        except TimeoutException:
            self.log("[KFin] No options rendered after opening the dropdown.")
            return None

        prefix = company_prefix.strip().lower()
        for opt in options:
            try:
                text = opt.text.strip()
                if text.lower().startswith(prefix):
                    self.log(f'[KFin] Selecting "{text}".')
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
                    return text
            except StaleElementReferenceException:
                continue

        # Not found -> close the dropdown so the next poll starts clean.
        ActionChains(driver).send_keys(Keys.ESCAPE).perform()
        return None

    def _wait_menu_closed(self, driver) -> None:
        """Wait for the MUI dropdown list + backdrop to disappear."""
        try:
            WebDriverWait(driver, 5).until(
                EC.invisibility_of_element_located(
                    (By.CSS_SELECTOR, "ul[role='listbox']")
                )
            )
        except TimeoutException:
            pass

    def enter_pan(self, driver, pan: str) -> None:
        self._wait_menu_closed(driver)
        field = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located(self.PAN_INPUT)
        )
        driver.execute_script(
            "arguments[0].scrollIntoView({block:'center'});", field
        )
        try:
            field.clear()
            field.click()
            field.send_keys(pan)
        except Exception:
            # JS fallback that also fires the event React/MUI listens for.
            driver.execute_script(
                "const el=arguments[0], v=arguments[1];"
                "const set=Object.getOwnPropertyDescriptor("
                "window.HTMLInputElement.prototype,'value').set;"
                "set.call(el, v);"
                "el.dispatchEvent(new Event('input',{bubbles:true}));",
                field,
                pan,
            )
        got = field.get_attribute("value")
        if (got or "").strip().upper() != pan.strip().upper():
            self.log(f"[KFin] WARNING: PAN field shows '{got}', expected '{pan}'.")

    def click_submit(self, driver) -> None:
        self._wait_menu_closed(driver)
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

    def read_result(
        self, driver, timeout: int = 30
    ) -> Tuple[Optional[str], Dict[str, str]]:
        """Wait for the result table. Returns (status_text, {label: value}).

        Returns (None, {}) if no table appears (allotment likely not out yet).
        """
        try:
            WebDriverWait(driver, timeout).until(
                EC.presence_of_element_located(self.RESULT_TABLE)
            )
        except TimeoutException:
            return None, {}

        time.sleep(0.5)  # let all rows render

        status = ""
        try:
            status = driver.find_element(*self.STATUS_CHIP).text.strip()
        except NoSuchElementException:
            pass

        data: Dict[str, str] = {}
        for cell in driver.find_elements(*self.RESULT_CELLS):
            try:
                label = (
                    cell.find_element(By.TAG_NAME, "a")
                    .text.strip()
                    .rstrip(":")
                    .strip()
                )
                value = cell.find_element(By.TAG_NAME, "b").text.strip()
                if label:
                    data[label] = value
            except (NoSuchElementException, StaleElementReferenceException):
                continue
        return status, data

    def check_allotment(
        self, driver, company_prefix: str, pan: str
    ) -> PollResult:
        driver.get(self.url)
        time.sleep(3)  # let the MUI app render

        matched = self.open_and_select_company(driver, company_prefix)
        if not matched:
            return PollResult(
                registrar=self.name,
                company_found=False,
                message=f'"{company_prefix}" not listed yet on {self.name}.',
            )

        self.enter_pan(driver, pan)
        self.click_submit(driver)

        status, data = self.read_result(driver)
        if not data:
            return PollResult(
                registrar=self.name,
                company_found=True,
                matched_company=matched,
                message="IPO listed but no result table (allotment likely not finalized).",
            )

        qty = to_int(find_field_ci(data, "Allotted"))
        applied = to_int(find_field_ci(data, "Applied", "Shares Applied"))
        name = find_field_ci(data, "Name") or ""

        record = AllotmentRecord(
            applicant_name=name,
            allotted=qty,
            applied=applied,
            status=status or "",
            raw_data=data,
        )
        return PollResult(
            registrar=self.name,
            company_found=True,
            matched_company=matched,
            records=[record],
        )
