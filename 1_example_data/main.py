"""
Step 1: get the EXAMPLE DATA, the 10-K annual reports of the "Magnificent 7".

Makes sure your settings are in autograph/.env, downloads each company's 10-K
from SEC EDGAR, converts it to one clean Markdown file, and then shows what's in
those files, because what AutoGraph receives decides what it can build.

    python main.py                   fiscal year 2025 (the demo)
    python main.py years=2023,2024   add fiscal years 2023 and 2024

Years are fiscal years, as each company reports them (and as they appear in the
file names). Files already downloaded are kept, so each run adds to what's there.

This folder holds only code. Everything it writes goes in ../data/:

    ../data/sec-edgar-filings/   raw downloads (the full SEC submission, ~10-20 MB each)
    ../data/10k_markdown/        one readable .md file per company per year  <- step 2 uploads these
"""
import os
import re
import sys
from getpass import getpass
from pathlib import Path

from bs4 import BeautifulSoup
from markdownify import markdownify
from sec_edgar_downloader import Downloader

# The settings and helpers shared by every step are in demo_shared_tools.py,
# in the folder above this one.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from demo_shared_tools import (
    DATA_DIR,
    FILINGS_DIR,
    SEC_USER_AGENT,
    filing_title,
    find_env_file,
    heading,
    parse_filing_title,
    sec_contact_email,
)


# =============================================================================
# Settings for this step
# =============================================================================
#
# DATA_DIR and FILINGS_DIR (where the Markdown 10-Ks go) are shared by every
# step: see demo_shared_tools.py.

# The companies to download, by stock ticker.
COMPANIES = ["MSFT", "AAPL", "GOOGL", "AMZN", "META", "TSLA", "NVDA"]

# The fiscal year the demo is built on. `years=...` on the command line downloads
# other years instead; the summary at the end flags any file not from this year.
FISCAL_YEAR = 2025

# Where the raw downloads go: data/sec-edgar-filings/ (the downloader names
# that subfolder itself, inside the folder we give it).
RAW_DIR = DATA_DIR / "sec-edgar-filings"

# AutoGraph's chunk size in step 3 (with 100 tokens of overlap).
CHUNK_TOKENS = 1_200

# What step 0's local install answers on.
LOCAL_URL = "https://127.0.0.1:8529"

# The settings every step needs, asked for when missing:
# (key, question, hidden?, default)
SETTINGS = [
    ("ARANGO_URL", "Arango platform URL", False, LOCAL_URL),
    ("ARANGO_USERNAME", "Arango username", False, "root"),
    ("ARANGO_PASSWORD", "Arango password", True, None),
    ("OPENAI_API_KEY", "your OpenAI API key (AutoGraph and the retrievers call OpenAI with it)", True, None),
    ("MY_EMAIL", "your email, for the SEC (not Arango): needed to download filings", False, None),
]

# A .env with empty values, for those who'd rather fill it in themselves.
ENV_TEMPLATE = """# Settings for the AutoGraph demo, shared by every step. Fill in each value.

# Your Arango Contextual Data Platform (step 0's local install: https://127.0.0.1:8529, root, test)
ARANGO_URL=
ARANGO_USERNAME=
ARANGO_PASSWORD=

# Only for a platform with a self-signed certificate, such as step 0's local install:
# ARANGO_VERIFY_TLS=false

# your OpenAI API key (AutoGraph and the retrievers call OpenAI with it)
OPENAI_API_KEY=

# your email, for the SEC (not Arango): needed to download filings
MY_EMAIL=
"""


# =============================================================================
# The work, one function per stage
# =============================================================================

# -----------------------------------------------------------------------------
# 1. Settings: make sure autograph/.env has what every step needs
# -----------------------------------------------------------------------------
#
# - No .env yet: enter the settings here, or get a .env with empty values to fill in.
# - A .env with some values missing: asks for just those (press Enter to skip one).
# - A value already set in your shell counts as set.

def read_env(env_file):
    """{key: value} from a .env file (simple KEY=value lines; comments ignored)."""
    values = {}
    for line in env_file.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.split(" #")[0].strip().strip("\"'")
    return values


def set_env_value(env_file, key, value):
    """Fill in KEY=value: replace an empty or commented-out `KEY=` line, or add the line."""
    lines = env_file.read_text().splitlines() if env_file.is_file() else []
    for i, line in enumerate(lines):
        name, _, current = line.partition("=")
        empty = line.startswith(f"{key}=") and not current.split("#")[0].strip()
        commented_out = name.lstrip("# ").strip() == key and line.lstrip().startswith("#")
        if empty or commented_out:
            lines[i] = f"{key}={value}"
            break
    else:
        lines.append(f"{key}={value}")
    env_file.write_text("\n".join(lines) + "\n")


def ask(key, question, hidden, default, settings):
    """Ask for one setting; '' when skipped."""
    if key == "ARANGO_PASSWORD" and settings.get("ARANGO_URL") == LOCAL_URL:
        default = "test"  # the local install's default
    prompt = f"  {question}{f' [{default}]' if default else ''}: "
    while True:
        value = (getpass(prompt) if hidden else input(prompt)).strip() or (default or "")
        if key == "MY_EMAIL" and value and "@" not in value:
            print(f"    `{value}` is not an email address, try again (or press Enter to skip)")
            continue
        return value


def check_env():
    heading(
        "Check your settings",
        "Every step reads them from autograph/.env. This step needs only MY_EMAIL; "
        "the others are asked for now so later steps can run.",
    )

    env_file = find_env_file()
    interactive = sys.stdin.isatty()

    if not env_file.is_file():
        print(f"   No .env file yet. The demo keeps its settings in {env_file}.")
        if not interactive:
            env_file.write_text(ENV_TEMPLATE)
            sys.exit("Created it with empty values: fill them in, then run  source _run.sh  again.")
        print("   1) enter them here (recommended)\n   2) create the file with empty values, and edit it yourself")
        if input("   Choose [1/2]: ").strip() == "2":
            env_file.write_text(ENV_TEMPLATE)
            sys.exit(f"\nCreated {env_file}. Fill in each value, then run  source _run.sh  again.")
        env_file.write_text(ENV_TEMPLATE)

    in_file = read_env(env_file)
    settings = {key: os.environ.get(key, "").strip() or in_file.get(key, "") for key, *_ in SETTINGS}
    missing = [s for s in SETTINGS if not settings[s[0]]]

    if not missing:
        print(f"   = all set in {env_file}")
        return
    if not interactive:
        print(f"   Missing in {env_file}: {', '.join(s[0] for s in missing)}. Fill them in before the steps that need them.")
        return

    print(f"\n   The demo needs these settings. Enter them here, or edit {env_file} later.")
    print("   (Press Enter to skip one, or to take the [default].)")
    for key, question, hidden, default in missing:
        value = ask(key, question, hidden, default, settings)
        if not value:
            continue
        settings[key] = value
        set_env_value(env_file, key, value)
        shown = value if not hidden else f"{value[:3]}...{value[-4:]}" if len(value) >= 12 else "hidden"
        print(f"    saved {key} ({shown})")
        # A local platform uses a self-signed certificate: TLS checks must be off for it.
        if key == "ARANGO_URL" and any(h in value for h in ("127.0.0.1", "localhost")) \
                and "ARANGO_VERIFY_TLS" not in read_env(env_file):
            set_env_value(env_file, "ARANGO_VERIFY_TLS", "false")
            print("    saved ARANGO_VERIFY_TLS (false: a local platform uses a self-signed certificate)")

    still_missing = [key for key, *_ in SETTINGS if not settings[key]]
    if still_missing:
        print(f"\n   Still missing: {', '.join(still_missing)}. Add them to {env_file} before the steps that need them.")


# -----------------------------------------------------------------------------
# 2. Download the 10-Ks from SEC EDGAR
# -----------------------------------------------------------------------------

def header_value(raw, field):
    """
    Read one field from the plain-text SEC header, e.g. 'COMPANY CONFORMED NAME'.
    """
    return re.search(rf"{field}:\s*(.+)", raw).group(1).strip()


def downloaded_filings(ticker):
    """
    {fiscal year: filing} for everything already downloaded for this company.
    """
    filings = {}

    for filing in (RAW_DIR / ticker / "10-K").glob("*/full-submission.txt"):
        # The header is at the top: the first 5000 characters are enough.
        with filing.open(errors="ignore") as f:
            period = header_value(f.read(5000), "CONFORMED PERIOD OF REPORT")  # e.g. 20240928

        # The fiscal year is the first four digits of the period.
        filings[int(period[:4])] = filing

    return filings


def download(years):
    heading(
        "Download the 10-Ks",
        f"Fiscal year {', '.join(map(str, years))} for {len(COMPANIES)} companies, into {RAW_DIR}. "
        "The SEC asks for a contact email (MY_EMAIL), not credentials.",
    )

    dl = Downloader(SEC_USER_AGENT, sec_contact_email(), DATA_DIR)

    for ticker in COMPANIES:
        if all(y in downloaded_filings(ticker) for y in years):
            print(f"   = {ticker}: already downloaded")
        else:
            # A fiscal-year-Y report is filed in year Y or early Y+1,
            # so "filed after Jan 1 of Y" covers it.
            print(f"   + {ticker}: downloading 10-Ks filed since {min(years)}...")
            dl.get("10-K", ticker, after=f"{min(years)}-01-01")


# -----------------------------------------------------------------------------
# 3. Convert each 10-K to Markdown
# -----------------------------------------------------------------------------
#
# A full-submission.txt bundles ~100 documents: the 10-K itself, exhibits,
# XBRL data, images. We keep only the 10-K, which is the first document.

def tidy_table_row(line):
    """
    SEC tables are full of empty spacer cells; keep only the cells with content.
    """
    # Split the Markdown row "| a | b | c |" into its cells.
    cells = [c.strip() for c in line.strip().strip("|").split("|")]

    # Drop empty cells, lone "$" / "%" cells, and "---" separator cells.
    cells = [c for c in cells if c not in ("", "$", "%") and not c.startswith("---")]

    # Nothing left: drop the row entirely.
    if cells:
        return "| " + " | ".join(cells) + " |"
    else:
        return ""


def convert_filing(filing, ticker):
    """
    Turn one downloaded full-submission.txt into a Markdown file in FILINGS_DIR.
    """
    raw = filing.read_text(errors="ignore")

    # Who filed it, and for which fiscal year.
    company = header_value(raw, "COMPANY CONFORMED NAME")
    period = header_value(raw, "CONFORMED PERIOD OF REPORT")  # e.g. 20240928
    fiscal_year_end = f"{period[:4]}-{period[4:6]}-{period[6:]}"

    # The 10-K is the HTML between the first <TEXT> and </TEXT> tags.
    html = raw.split("<TEXT>", 1)[1].split("</TEXT>", 1)[0]
    soup = BeautifulSoup(html, "html.parser")

    # Remove the hidden XBRL tags: they are not readable text.
    for hidden in soup.find_all("ix:header"):
        hidden.decompose()

    # HTML -> Markdown. Images can't be uploaded as text, so drop them.
    text = markdownify(str(soup), strip=["img"])

    # Clean up line by line: tidy table rows, trim everything else,
    # and drop the leftover XML declaration.
    lines = [
        tidy_table_row(l) if l.startswith("|") else l.strip()
        for l in text.splitlines()
        if not l.startswith("xml version")
    ]

    # Collapse runs of blank lines into a single blank line.
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(lines))

    # A title line, so every chunk AutoGraph cuts from this file can be traced
    # back to the company and year.
    title = filing_title(company, ticker, fiscal_year_end) + "\n\n"

    out_file = FILINGS_DIR / f"{ticker}_FY{period[:4]}_10-K.md"
    out_file.write_text(title + body)

    print(f"   + wrote {out_file.name}  ({len(body) // 1000:,} KB)")


def convert(years):
    heading(
        "Convert them to Markdown",
        f"One file per company per year, into {FILINGS_DIR}. Tables stay tables, "
        "so the LLM can read the figures.",
    )

    FILINGS_DIR.mkdir(parents=True, exist_ok=True)

    for ticker in COMPANIES:
        filings = downloaded_filings(ticker)

        for year in years:
            if year in filings:
                convert_filing(filings[year], ticker)
            else:
                print(f"   ! {ticker}: no 10-K for fiscal year {year}")


# -----------------------------------------------------------------------------
# 4. Inspect what AutoGraph will receive
# -----------------------------------------------------------------------------

def inspect():
    files = sorted(FILINGS_DIR.glob("*.md"))

    heading(
        "What step 2 will upload",
        f"Every file in {FILINGS_DIR}, with an estimate of the LLM's work in step 3.",
    )

    if not files:
        sys.exit(f"No files in {FILINGS_DIR}.")

    # --- One line per file: company, fiscal year, size, estimated work --------
    print(
        f"\n  {'file':<22} {'company':<26} {'fiscal year ended':<18} "
        f"{'size':>7} {'~tokens':>9} {'~chunks':>8}"
    )

    total_tokens = 0

    for f in files:
        text = f.read_text()

        # convert_filing() put "# <company> (<ticker>) Form 10-K, fiscal year ended <date>" first.
        parsed = parse_filing_title(text.splitlines()[0])

        if parsed:
            company, _, year_end = parsed
        else:
            company, _, year_end = ("?", "?", "?")

        # Rule of thumb: ~4 characters per token for English.
        tokens = len(text) // 4
        total_tokens += tokens

        # Chunks overlap by 100 tokens, so each one adds CHUNK_TOKENS - 100 new tokens.
        chunks = tokens // (CHUNK_TOKENS - 100) + 1

        print(
            f"  {f.name:<22} {company[:26]:<26} {year_end:<18} "
            f"{len(text) // 1000:>5} KB {tokens:>9,} "
            f"{chunks:>8}"
        )

    print(
        f"\n  total: {len(files)} files, ~{total_tokens:,} tokens, "
        f"~{total_tokens // (CHUNK_TOKENS - 100):,} chunks "
        "for the LLM to read in step 3"
    )

    # --- Warn about files from another fiscal year ----------------------------
    others = [f.name for f in files if f"_FY{FISCAL_YEAR}_" not in f.name]

    if others:
        print(
            f"\n  ! not fiscal {FISCAL_YEAR}: {', '.join(others)}. Step 2 will upload these too; "
            "delete them first if you don't want them in the graph."
        )

    # --- The outline every 10-K shares ----------------------------------------
    # Every 10-K has the same skeleton (Items 1 to 16), which is why step 2 will
    # put them all in one cluster. Show it for the first file.
    sample = files[0]

    # Every "Item 1.", "Item 1A.", ... heading line.
    items = [
        line.strip()
        for line in sample.read_text().splitlines()
        if re.match(r"\s*Item\s+\d+[A-C]?\.", line)
    ]

    # The table of contents repeats each heading: keep the first.
    seen = set()
    outline = []

    for item in items:
        key = item.split(".")[0]

        if key not in seen:
            seen.add(key)
            outline.append(item[:90])

    print(f"\nThe SEC template every 10-K follows ({sample.name}):")

    for line in outline:
        print(f"  {line}")

    # --- A sample table row ---------------------------------------------------
    # Tables survive the conversion as Markdown rows, which the LLM can read.
    row = next(
        (
            l
            for l in sample.read_text().splitlines()
            if l.startswith("| Total net sales") or l.startswith("| Total revenues")
        ),
        None,
    )

    if row:
        print(f"\nA table row, as the LLM will see it:\n  {row}")


# =============================================================================
# Main
# =============================================================================

def main():
    # Which fiscal years, from the command line:
    #   years=2023,2024  ->  [2023, 2024].   No years given  ->  [FISCAL_YEAR].
    arg = next((a for a in sys.argv[1:] if a.startswith("years=")), None)

    if arg:
        years = [int(y) for y in arg.removeprefix("years=").split(",")]
    else:
        years = [FISCAL_YEAR]

    check_env()
    download(years)
    convert(years)
    inspect()

    print("\nNext: step 2 uploads these files and builds the corpus graph.  cd ../2_corpus_graph && source _run.sh")


if __name__ == "__main__":
    main()
