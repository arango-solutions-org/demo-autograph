"""
Step 1: get the EXAMPLE DATA, the 10-K annual reports of the "Magnificent 7".

Asks for any missing settings (saved to ../.env), downloads each company's 10-K from
SEC EDGAR, converts it to one clean Markdown file, then shows what's in those files.

    python main.py                   fiscal year 2025 (the demo)
    python main.py years=2023,2024   other fiscal years (files already downloaded are kept)

Everything it writes goes in ../data/:
    ../data/sec-edgar-filings/   raw downloads (the full SEC submission, ~10-20 MB each)
    ../data/10k_markdown/        one .md file per company per year  <- step 2 uploads these
"""
# The sec-edgar-downloader package is a thin wrapper around the SEC's own EDGAR API.
import os, re, sys, getpass, fupi
from bs4 import BeautifulSoup
from markdownify import markdownify
from sec_edgar_downloader import Downloader
from demo_shared_tools import ROOT, DATA_DIR, FILINGS_DIR, FILING_TITLE, SEC_USER_AGENT, heading

COMPANIES = ["MSFT", "AAPL", "GOOGL", "AMZN", "META", "TSLA", "NVDA"]
FISCAL_YEAR = 2025
RAW_DIR = DATA_DIR / "sec-edgar-filings"  # the downloader names this subfolder itself
CHUNK_TOKENS = 1_200                      # AutoGraph's chunk size in step 3 (100 tokens overlap)
arg = next((a for a in sys.argv[1:] if a.startswith("years=")), "")
YEARS = [int(y) for y in arg.removeprefix("years=").split(",")] if arg else [FISCAL_YEAR]

# Settings every step needs: (key, question, default). Missing ones are asked for and saved to ../.env
SETTINGS = [
    ("ARANGO_URL", "Arango platform URL", "https://127.0.0.1:8529"),  # step 0's local install
    ("ARANGO_USERNAME", "Arango username", "root"),
    ("ARANGO_PASSWORD", "Arango password (local install: test)", ""),
    ("OPENAI_API_KEY", "your OpenAI API key (AutoGraph and the retrievers call OpenAI with it)", ""),
    ("MY_EMAIL", "your email, for the SEC (not Arango): needed to download filings", ""),
]

heading("Check your settings", f"Every step reads them from {ROOT / '.env'}.")
for key, question, default in SETTINGS:
    if not os.getenv(key):
        ask = getpass.getpass if key in ("ARANGO_PASSWORD", "OPENAI_API_KEY") else input  # hide secrets
        os.environ[key] = ask(f"  {question} [{default}]: ").strip() or default
        with open(ROOT / ".env", "a") as f:
            f.write(f"{key}={os.environ[key]}\n")
            if key == "ARANGO_URL" and "127.0.0.1" in os.environ[key]:
                f.write("ARANGO_VERIFY_TLS=false\n")  # the local install uses a self-signed certificate


def header_value(raw, field):
    """One field of the plain-text SEC header, e.g. 'COMPANY CONFORMED NAME'."""
    return re.search(rf"{field}:\s*(.+)", raw).group(1).strip()


def downloaded_filings(ticker):
    """{fiscal year: full-submission.txt} of everything already downloaded for a company."""
    return {int(header_value(f.read_text(errors="ignore")[:5000], "CONFORMED PERIOD OF REPORT")[:4]): f
            for f in (RAW_DIR / ticker / "10-K").glob("*/full-submission.txt")}


def tidy_table_row(line):
    """SEC tables are full of empty spacer cells: keep only cells with content."""
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    cells = [c for c in cells if c not in ("", "$", "%") and not c.startswith("---")]
    return "| " + " | ".join(cells) + " |" if cells else ""


# 1. Download the 10-Ks (the SEC asks for a contact email, not credentials)
heading("Download the 10-Ks", f"Fiscal year {', '.join(map(str, YEARS))} for {len(COMPANIES)} companies, into {RAW_DIR}.")
dl = Downloader(SEC_USER_AGENT, os.environ["MY_EMAIL"], DATA_DIR)
for ticker in COMPANIES:
    if not all(y in downloaded_filings(ticker) for y in YEARS):
        print(f"   + {ticker}: downloading 10-Ks filed since {min(YEARS)} ...")
        dl.get("10-K", ticker, after=f"{min(YEARS)}-01-01")  # a fiscal-year-Y report is filed in Y or early Y+1


# 2. Convert to Markdown. A full-submission.txt bundles ~100 documents; the 10-K is the first one.
heading("Convert them to Markdown", f"One file per company per year, into {FILINGS_DIR}. Tables stay tables.")
FILINGS_DIR.mkdir(parents=True, exist_ok=True)
for ticker in COMPANIES:
    filings = downloaded_filings(ticker)
    for year in YEARS:
        raw = filings[year].read_text(errors="ignore")
        company = header_value(raw, "COMPANY CONFORMED NAME")
        period = header_value(raw, "CONFORMED PERIOD OF REPORT")          # e.g. 20250927
        soup = BeautifulSoup(raw.split("<TEXT>", 1)[1].split("</TEXT>", 1)[0], "html.parser")  # the 10-K's HTML
        for hidden in soup.find_all("ix:header"):
            hidden.decompose()                                            # hidden XBRL tags: not readable text
        text = markdownify(str(soup), strip=["img"])                      # HTML -> Markdown, no images
        lines = [tidy_table_row(l) if l.startswith("|") else l.strip() for l in text.splitlines() if not l.startswith("xml version")]
        body = re.sub(r"\n{3,}", "\n\n", "\n".join(lines))                # collapse runs of blank lines
        title = f"# {company} ({ticker}) Form 10-K, fiscal year ended {period[:4]}-{period[4:6]}-{period[6:]}"  # matches FILING_TITLE
        out_file = FILINGS_DIR / f"{ticker}_FY{period[:4]}_10-K.md"
        out_file.write_text(title + "\n\n" + body)
        print(f"   + wrote {out_file.name}  ({len(body) // 1000:,} KB)")


# 3. Inspect what AutoGraph will receive
files = sorted(FILINGS_DIR.glob("*.md"))
heading("What step 2 will upload", f"Every file in {FILINGS_DIR}, with an estimate of the LLM's work in step 3.")
print(f"\n  {'file':<22} {'company':<26} {'fiscal year ended':<18} {'size':>7} {'~tokens':>9} {'~chunks':>8}")
total_tokens = 0
for f in files:
    text = f.read_text()
    company, _, year_end = re.match(FILING_TITLE, text).groups()
    tokens = len(text) // 4                                               # ~4 characters per token
    total_tokens += tokens
    print(f"  {f.name:<22} {company[:26]:<26} {year_end:<18} {len(text) // 1000:>5} KB {tokens:>9,} {tokens // (CHUNK_TOKENS - 100) + 1:>8}")
print(f"\n  total: {len(files)} files, ~{total_tokens:,} tokens, ~{total_tokens // (CHUNK_TOKENS - 100):,} chunks for the LLM to read in step 3")

# Every 10-K follows the same SEC template (Items 1 to 16): that's why step 2 puts them all in one cluster
sample = files[0].read_text().splitlines()
outline = {}
for line in sample:
    if re.match(r"\s*Item\s+\d+[A-C]?\.", line):
        outline.setdefault(line.strip().split(".")[0], line.strip()[:90])  # first of each (the TOC repeats them)
print(f"\nThe SEC template every 10-K follows ({files[0].name}):")
print("\n".join(f"  {item}" for item in outline.values()))

row = next((l for l in sample if l.startswith(("| Total net sales", "| Total revenues"))), None)
if row:
    print(f"\nA table row, as the LLM will see it:\n  {row}")

print("\nNext: step 2 uploads these files and builds the corpus graph.  cd ../2_corpus_graph && source _run.sh")
