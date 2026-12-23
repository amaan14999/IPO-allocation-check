# IPO Allotment Poller (KFintech & MUFG Intime)

> A small unattended Selenium script to poll **KFintech** and **MUFG Intime** (formerly Link Intime) IPO allotment status pages and report results for a company matching a configurable name prefix.

## Supported Registrars

| Registrar | Key / Aliases | Portal URL |
|---|---|---|
| **KFintech** | `kfin`, `kfintech` | https://ipostatus.kfintech.com/ |
| **MUFG Intime** | `mufg`, `mufg-intime`, `linkintime` | https://in.mpms.mufg.com/Initial_Offer/public-issues.html |
| **Auto (default)** | `auto` | Checks KFintech first, then MUFG Intime on each poll until the company is found |

## What it does

- Opens the configured registrar portal(s) in Chrome
- Polls the IPO dropdown until a company whose name starts with `COMPANY_PREFIX` appears
- Submits your PAN and parses the result table(s):
  - **KFintech**: reads the Material UI result table and status chip
  - **MUFG Intime**: ensures PAN mode is selected, handles multiple application tables under `#tbl_DetSec`, and handles jQuery UI alert modals (e.g. `No Record Found!!`)
- Logs whether shares were allotted (including applied/allotted counts and category) and stops once a definitive result is received

## Requirements

- Python 3.8+
- Chrome browser installed
- Python packages:
  - `selenium`
  - `webdriver-manager` (optional but recommended)
  - `python-dotenv`

Install with:

```bash
pip install -r requirements.txt
```

## Configuration

Create a `.env` file in the project root (see `.env.example`), or pass CLI flags / environment variables.

IMPORTANT: `.env` entries should not include spaces around `=`. Example:

```env
COMPANY_PREFIX=CARLSBERG
PAN=YOURPAN123
REGISTRAR=auto
# Optional overrides:
# POLL_INTERVAL=300
# MAX_POLLS=288
# HEADLESS=false
```

## Usage

### Run using `.env` (auto-detects KFin or MUFG)

```bash
python ipo_allotment.py
```

### Poll MUFG Intime specifically

```bash
python ipo_allotment.py --registrar mufg
```

### Poll KFintech specifically

```bash
python ipo_allotment.py --registrar kfin
```

### Run headless or as a one-off check

```bash
# Headless polling on MUFG
python ipo_allotment.py --registrar mufg --headless

# Single check and exit (no sleep loop)
python ipo_allotment.py --registrar mufg --company CARLSBERG --pan YOURPAN123 --once --headless
```

### CLI Options

| Flag | Env Var | Default | Description |
|---|---|---|---|
| `-r`, `--registrar` | `REGISTRAR` | `auto` | `auto`, `kfin`, or `mufg` (and aliases like `linkintime`) |
| `-c`, `--company` | `COMPANY_PREFIX` | — | Case-insensitive starting prefix of the IPO company name |
| `-p`, `--pan` | `PAN` | — | 10-character PAN number |
| `--interval` | `POLL_INTERVAL` | `300` | Seconds between poll attempts |
| `--max-polls` | `MAX_POLLS` | `288` | Maximum poll attempts before stopping |
| `--headless` / `--headed` | `HEADLESS` | `false` | Run Chrome headless (background) or visible |
| `--once` | — | `false` | Run a single poll attempt and exit |

## Windows: set env for one session

- CMD:

```bat
set COMPANY_PREFIX=CARLSBERG
set PAN=YOURPAN123
set REGISTRAR=mufg
python ipo_allotment.py
```

- PowerShell:

```powershell
$env:COMPANY_PREFIX='CARLSBERG'; $env:PAN='YOURPAN123'; $env:REGISTRAR='mufg'; python ipo_allotment.py
```
