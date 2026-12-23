#!/usr/bin/env python3
"""
IPO Allotment Poller (KFintech & MUFG Intime)
=============================================
Unattended Selenium poller supporting:
  - KFintech    : https://ipostatus.kfintech.com/
  - MUFG Intime : https://in.mpms.mufg.com/Initial_Offer/public-issues.html

Flow:
  1. Open the configured registrar page(s) in Chrome (or check both in 'auto' mode).
  2. Poll the IPO company dropdown until a company whose name starts with
     COMPANY_PREFIX appears.
  3. Select it, enter the PAN, click Submit.
  4. Read the result table(s):
       - Numeric allotment value found -> log all application records and stop
       - Not listed / no record yet    -> wait POLL_INTERVAL seconds and retry

Requirements:
  pip install selenium webdriver-manager python-dotenv
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import datetime
from typing import List, Optional, Sequence

from dotenv import load_dotenv
from selenium import webdriver
from selenium.webdriver.chrome.options import Options

from registrars import (
    AllotmentRecord,
    BaseRegistrar,
    PollResult,
    get_registrars,
    normalize_registrar,
)

load_dotenv()


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "y", "on")


# ----------------------------- CONFIG ---------------------------------
# Defaults can be overridden via .env / environment variables or CLI flags.
REGISTRAR = os.getenv("REGISTRAR", "auto")  # "auto", "kfin", or "mufg"
COMPANY_PREFIX = os.getenv("COMPANY_PREFIX")  # matched case-insensitively at start
PAN = os.getenv("PAN")  # 10-character PAN
POLL_INTERVAL = _env_int("POLL_INTERVAL", 300)  # seconds between polls (5 min)
MAX_POLLS = _env_int("MAX_POLLS", 288)  # 288 * 5min ~= 24h, then give up
HEADLESS = _env_bool("HEADLESS", False)  # False = visible Chrome; True = background
# ----------------------------------------------------------------------


def log(msg: str) -> None:
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def build_driver(headless: bool = HEADLESS) -> webdriver.Chrome:
    opts = Options()
    if headless:
        opts.add_argument("--headless=new")
    opts.add_argument("--window-size=1200,900")
    opts.add_argument("--disable-blink-features=AutomationControlled")
    try:
        # Preferred: webdriver-manager downloads the driver matching your Chrome
        # and points Selenium straight at it, ignoring any stale driver on PATH.
        from selenium.webdriver.chrome.service import Service
        from webdriver_manager.chrome import ChromeDriverManager

        return webdriver.Chrome(
            service=Service(ChromeDriverManager().install()), options=opts
        )
    except ImportError:
        # Fallback: rely on Selenium's built-in manager.
        return webdriver.Chrome(options=opts)


def format_record_summary(
    registrar_name: str, matched_company: str, record: AllotmentRecord
) -> str:
    """Format a single definitive AllotmentRecord into a concise log line."""
    qty = record.allotted if record.allotted is not None else 0
    verdict = "ALLOTTED" if qty > 0 else "NOT ALLOTTED"
    parts = [verdict, registrar_name]
    if matched_company:
        parts.append(matched_company)
    if record.category:
        parts.append(record.category)
    if record.applicant_name:
        parts.append(record.applicant_name)
    share_label = "share" if qty == 1 else "shares"
    if record.applied is not None:
        parts.append(f"{qty} / {record.applied} {share_label}")
    else:
        parts.append(f"{qty} {share_label}")
    if record.status:
        parts.append(f"chip: '{record.status}'")
    if record.note:
        parts.append(f"note: {record.note}")
    return "  |  ".join(parts)


def log_poll_result(result: PollResult) -> None:
    """Log detailed output for a registrar result that returned records."""
    for idx, rec in enumerate(result.records, start=1):
        prefix = (
            f"Result [{result.registrar}] (#{idx})"
            if len(result.records) > 1
            else f"Result [{result.registrar}]"
        )
        extras = []
        if rec.status:
            extras.append(f"status chip: '{rec.status}'")
        if rec.category:
            extras.append(f"category: '{rec.category}'")
        extras.append(f"row data: {rec.raw_data}")
        if rec.note:
            extras.append(f"note: '{rec.note}'")
        log(f"{prefix} -> {', '.join(extras)}")

    for rec in result.records:
        if rec.allotted is not None:
            log(
                format_record_summary(
                    result.registrar, result.matched_company, rec
                )
            )


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Poll KFintech and/or MUFG Intime IPO allotment status portals."
    )
    parser.add_argument(
        "-r",
        "--registrar",
        default=None,
        help=(
            "Registrar to poll: 'auto' (checks KFin then MUFG), 'kfin', or 'mufg' "
            "(also accepts aliases like 'kfintech' or 'linkintime'). "
            "Overrides REGISTRAR env var."
        ),
    )
    parser.add_argument(
        "-c",
        "--company",
        default=None,
        help="Case-insensitive starting prefix of the IPO company name (overrides COMPANY_PREFIX).",
    )
    parser.add_argument(
        "-p",
        "--pan",
        default=None,
        help="10-character PAN number (overrides PAN).",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=None,
        help=f"Seconds between polls (default: {POLL_INTERVAL}).",
    )
    parser.add_argument(
        "--max-polls",
        type=int,
        default=None,
        help=f"Maximum poll attempts before giving up (default: {MAX_POLLS}).",
    )
    headless_group = parser.add_mutually_exclusive_group()
    headless_group.add_argument(
        "--headless",
        action="store_true",
        default=None,
        help="Run Chrome in headless (background) mode.",
    )
    headless_group.add_argument(
        "--headed",
        action="store_false",
        dest="headless",
        help="Run Chrome with a visible browser window.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single poll attempt and exit without waiting.",
    )
    return parser


def resolve_config(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    args = build_arg_parser().parse_args(argv)
    registrar_raw = args.registrar if args.registrar is not None else REGISTRAR
    args.registrar = normalize_registrar(registrar_raw)
    args.company = (
        args.company if args.company is not None else COMPANY_PREFIX
    )
    args.pan = args.pan if args.pan is not None else PAN
    args.interval = (
        args.interval if args.interval is not None else POLL_INTERVAL
    )
    args.max_polls = 1 if args.once else (
        args.max_polls if args.max_polls is not None else MAX_POLLS
    )
    args.headless = (
        args.headless if args.headless is not None else HEADLESS
    )
    return args


def run_polling_loop(
    driver,
    registrars: List[BaseRegistrar],
    company_prefix: str,
    pan: str,
    poll_interval: int,
    max_polls: int,
) -> Optional[PollResult]:
    """Poll the given registrar(s) until a definitive allotment result is found."""
    registrar_names = ", ".join(r.name for r in registrars)
    log(
        f'Starting IPO allotment poller | registrars: [{registrar_names}] | '
        f'company prefix: "{company_prefix}" | interval: {poll_interval}s | '
        f"max polls: {max_polls}"
    )

    for attempt in range(1, max_polls + 1):
        captcha_hits = 0
        for reg in registrars:
            log(
                f'Poll #{attempt} [{reg.name}]: loading {reg.url} and checking '
                f'for "{company_prefix}"...'
            )
            result = reg.check_allotment(driver, company_prefix, pan)

            if result.captcha_detected:
                log(f"[{reg.name}] {result.message}")
                captcha_hits += 1
                continue

            if not result.company_found:
                log(f"[{reg.name}] {result.message}")
                continue

            if result.records:
                log_poll_result(result)
                if result.has_definitive_result:
                    return result
                log(
                    f"[{reg.name}] Result table present but no numeric allotted "
                    "quantity found. Check field labels or retry."
                )
            else:
                log(f"[{reg.name}] {result.message}")

            # Company was matched on this registrar; no need to check other
            # registrars in the same poll cycle.
            break

        if captcha_hits == len(registrars):
            log(
                "Stopping: all configured registrar(s) presented a visible CAPTCHA."
            )
            return None

        if attempt < max_polls:
            log(f"Waiting {poll_interval}s before next poll...")
            time.sleep(poll_interval)
    else:
        log("Gave up: reached max polls without a definitive result.")

    return None


def main(argv: Optional[Sequence[str]] = None) -> None:
    try:
        cfg = resolve_config(argv)
    except ValueError as exc:
        log(f"CONFIG ERROR: {exc}")
        sys.exit(2)

    if not cfg.company:
        log(
            "COMPANY_PREFIX not set — pass --company, export it, or add to a .env "
            "file (no spaces around '=')."
        )
        sys.exit(1)

    if not cfg.pan:
        log("PAN not set — pass --pan, export it, or add to a .env file.")
        sys.exit(1)

    if cfg.pan.strip().upper() == "ABCDE1234F":
        log("Set your real PAN instead of the placeholder 'ABCDE1234F'.")
        sys.exit(1)

    registrars = get_registrars(cfg.registrar, logger=log)
    driver = build_driver(headless=cfg.headless)
    try:
        run_polling_loop(
            driver=driver,
            registrars=registrars,
            company_prefix=cfg.company,
            pan=cfg.pan,
            poll_interval=cfg.interval,
            max_polls=cfg.max_polls,
        )
    except KeyboardInterrupt:
        log("Interrupted by user.")
    except Exception as exc:
        import traceback

        log(f"ERROR: {type(exc).__name__}: {exc}")
        traceback.print_exc()
    finally:
        if not cfg.headless and not cfg.once:
            try:
                input("\nPress Enter to close the browser...")
            except EOFError:
                pass
        driver.quit()


if __name__ == "__main__":
    main()
