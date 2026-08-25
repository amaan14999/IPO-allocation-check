# IPO Allotment Poller (KFin)

> A small unattended Selenium script to poll KFin's IPO allotment status page and report results for a company matching a configurable name prefix.

## What it does

- Opens https://ipostatus.kfintech.com/ in Chrome
- Polls the IPO dropdown until a company whose name starts with the configured prefix appears
- Submits your PAN and reads the result table; logs allotment quantity when available

## Requirements

- Python 3.8+
- Chrome browser installed
- Python packages:
  - `selenium`
  - `webdriver-manager` (optional but recommended)
  - `python-dotenv` (optional; makes loading a `.env` file easy)

Install with:

```bash
pip install selenium webdriver-manager python-dotenv
```

## Configuration

Create a `.env` file in the project root, or set environment variables in your shell. The script reads `COMPANY_PREFIX` and `PAN`.

IMPORTANT: `.env` entries must not include spaces around `=`. Example:

```
COMPANY_PREFIX=<STARTING_STRING_OF_COMPANY_NAME> #eg DHOOT
PAN=<PAN_NUMBER>
```

If you prefer not to use a `.env` file, set variables in your shell before running (examples below).

## Run

Headed (visible browser):

```bash
python ipo_allotment.py
```

Headless (background):

1. Edit `ipo_allotment.py` and set `HEADLESS = True` near the top.
2. Run:

```bash
python ipo_allotment.py
```

## Windows: set env for one session

- CMD:

```bat
set COMPANY_PREFIX=<STARTING_STRING_OF_COMPANY_NAME> #eg 'DHOOT'
set PAN=<PAN_NUMBER>
python ipo_allotment.py
```

- PowerShell:

```powershell
$env:COMPANY_PREFIX='<STARTING_STRING_OF_COMPANY_NAME>'; $env:PAN='<PAN_NUMBER>'; python ipo_allotment.py
```
