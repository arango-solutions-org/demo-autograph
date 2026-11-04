"""
Download 10-K annual reports from SEC EDGAR and save each one as a clean
Markdown file, ready to upload to Arango AutoGraph.

    python3 main.py                   # the latest 10-K of each company
    python3 main.py years=2023,2024   # add fiscal years 2023 and 2024 (part 2 of the demo)

Years are fiscal years, as each company reports them (and as they appear in the
file names). Files already in 10k_markdown/ are kept, so each run adds to what's there.

    sec-edgar-filings/   raw downloads (the full SEC submission, ~10-20 MB each)
    10k_markdown/        one readable .md file per company per year  <- AutoGraph input
"""
import os
import re
import sys
from pathlib import Path

from bs4 import BeautifulSoup
from dotenv import load_dotenv
from markdownify import markdownify
from sec_edgar_downloader import Downloader

COMPANIES = ["MSFT", "AAPL", "GOOGL", "AMZN", "META", "TSLA", "NVDA"]

# years=2024,2025  ->  [2024, 2025].  No years given  ->  None, meaning "the latest".
arg = next((a for a in sys.argv[1:] if a.startswith("years=")), None)
YEARS = [int(y) for y in arg.removeprefix("years=").split(",")] if arg else None

HERE = Path(__file__).parent
RAW_DIR = HERE / "sec-edgar-filings"
OUT_DIR = HERE / "10k_markdown"


def header_value(raw, field):
    """Read one field from the plain-text SEC header, e.g. 'COMPANY CONFORMED NAME'."""
    return re.search(rf"{field}:\s*(.+)", raw).group(1).strip()


def downloaded_filings(ticker):
    """{fiscal year: filing} for everything already downloaded for this company."""
    filings = {}
    for filing in (RAW_DIR / ticker / "10-K").glob("*/full-submission.txt"):
        with filing.open(errors="ignore") as f:
            period = header_value(f.read(5000), "CONFORMED PERIOD OF REPORT")  # e.g. 20240928
        filings[int(period[:4])] = filing
    return filings


def contact_email():
    """Your email, from MY_EMAIL in the nearest .env (this folder or any folder above).

    This is an SEC requirement, not an Arango one: SEC EDGAR asks every program that downloads
    from it to identify itself with a contact email (https://www.sec.gov/os/accessing-edgar-data).
    It's sent only to the SEC, in the User-Agent header.
    """
    for folder in (HERE, *HERE.parents):
        if (folder / ".env").is_file():
            load_dotenv(folder / ".env")
            break
    email = os.environ.get("MY_EMAIL", "").strip()
    if "@" not in email:
        sys.exit(
            "MY_EMAIL is not set. The SEC (not Arango) requires anyone downloading from EDGAR to\n"
            "identify themselves with a contact email: https://www.sec.gov/os/accessing-edgar-data\n"
            "Add a line like this to autograph/.env, then run again:\n\n"
            "    MY_EMAIL=you@example.com\n"
        )
    return email


# --- Step 1: download --------------------------------------------------------
# The SEC asks for a name and email (not credentials) so it knows who is calling.
dl = Downloader("Arango AutoGraph demo", contact_email(), HERE)

for ticker in COMPANIES:
    have = downloaded_filings(ticker)
    if YEARS is None and have:
        print(f"{ticker}: already downloaded")
    elif YEARS is None:
        print(f"{ticker}: downloading the latest 10-K...")
        dl.get("10-K", ticker, limit=1)
    elif all(y in have for y in YEARS):
        print(f"{ticker}: already downloaded")
    else:
        # A fiscal-year-Y report is filed in year Y or early Y+1, so "filed after Jan 1 of Y" covers it.
        print(f"{ticker}: downloading 10-Ks filed since {min(YEARS)}...")
        dl.get("10-K", ticker, after=f"{min(YEARS)}-01-01")


# --- Step 2: convert the chosen filings to Markdown -------------------------
# A full-submission.txt bundles ~100 documents: the 10-K itself, exhibits,
# XBRL data, images. We keep only the 10-K, which is the first document.

def tidy_table_row(line):
    """SEC tables are full of empty spacer cells; keep only the cells with content."""
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    cells = [c for c in cells if c not in ("", "$", "%") and not c.startswith("---")]
    return "| " + " | ".join(cells) + " |" if cells else ""


def convert(filing, ticker):
    raw = filing.read_text(errors="ignore")
    company = header_value(raw, "COMPANY CONFORMED NAME")
    period = header_value(raw, "CONFORMED PERIOD OF REPORT")  # e.g. 20240928
    fiscal_year_end = f"{period[:4]}-{period[4:6]}-{period[6:]}"

    # The 10-K is the HTML between the first <TEXT> and </TEXT> tags.
    html = raw.split("<TEXT>", 1)[1].split("</TEXT>", 1)[0]
    soup = BeautifulSoup(html, "html.parser")
    for hidden in soup.find_all("ix:header"):  # hidden XBRL tags, not readable text
        hidden.decompose()
    text = markdownify(str(soup), strip=["img"])  # images can't be uploaded as text

    lines = [tidy_table_row(l) if l.startswith("|") else l.strip() for l in text.splitlines()
             if not l.startswith("xml version")]
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(lines))

    # A title line, so every chunk AutoGraph cuts from this file can be traced
    # back to the company and year.
    title = f"# {company} ({ticker}) Form 10-K, fiscal year ended {fiscal_year_end}\n\n"

    out_file = OUT_DIR / f"{ticker}_FY{period[:4]}_10-K.md"
    out_file.write_text(title + body)
    print(f"wrote {out_file.name}  ({len(body) // 1000:,} KB)")


OUT_DIR.mkdir(exist_ok=True)

for ticker in COMPANIES:
    filings = downloaded_filings(ticker)
    for year in YEARS or [max(filings)]:
        if year in filings:
            convert(filings[year], ticker)
        else:
            print(f"{ticker}: no 10-K for fiscal year {year}")

print(f"\nDone! {len(list(OUT_DIR.glob('*.md')))} Markdown files in {OUT_DIR}")
