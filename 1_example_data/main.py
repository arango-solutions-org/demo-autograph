"""
Step 1: get the EXAMPLE DATA: SEC filings of the "Magnificent 7".

Asks for any missing settings (saved to ../.env), downloads each company's filings from
SEC EDGAR, converts each one to a clean Markdown file, then shows what's in those files.

    python main.py                   10-Ks for fiscal year 2025 (the demo), plus the latest other filings
    python main.py years=2023,2024   10-Ks for other fiscal years (files already downloaded are kept)

Everything it writes goes in ../data/:
    ../data/sec-edgar-filings/   raw downloads (the full SEC submission of each filing)
    ../data/sec_markdown/        one .md file per filing  <- step 2 uploads these
"""
# The sec-edgar-downloader package is a thin wrapper around the SEC's own EDGAR API.
import os, re, sys, getpass, fupi
from bs4 import BeautifulSoup
from markdownify import markdownify
from sec_edgar_downloader import Downloader
from demo_shared_tools import ROOT, DATA_DIR, FILINGS_DIR, SEC_USER_AGENT, heading

COMPANIES = ["MSFT", "AAPL", "GOOGL", "AMZN", "META", "TSLA", "NVDA"]
FISCAL_YEAR = 2025     # the 10-Ks the demo is built on
OTHER_FORMS = {        # form: how many of the latest to download, per company
    "8-K": 5,          # material events (M&A, leadership changes, product announcements)
    "DEF 14A": 1,      # proxy statement: we keep only its ballot (proposals + the board's FOR/AGAINST recommendation)
    "4": 5,            # insider transactions (small XML files)
    "SC 13D": 3,       # beneficial ownership over 5% by an activist holder
}
FORM4_CODES = {"P": "open-market purchase", "S": "open-market sale", "A": "grant or award", "M": "option exercise",
               "F": "shares withheld for tax", "G": "gift", "C": "conversion"}  # Form 4 transaction codes, in words
RAW_DIR = DATA_DIR / "sec-edgar-filings"  # the downloader names this subfolder itself
sys.setrecursionlimit(50_000)             # some proxy statements (DEF 14A) nest their HTML very deeply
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


def downloaded_10ks(ticker):
    """{fiscal year: full-submission.txt} of the 10-Ks already downloaded for a company."""
    return {int(header_value(f.read_text(errors="ignore")[:5000], "CONFORMED PERIOD OF REPORT")[:4]): f
            for f in (RAW_DIR / ticker / "10-K").glob("*/full-submission.txt")}


def documents(raw, *types):
    """The text of each document in a full-submission.txt (it bundles many) whose <TYPE> starts with one of `types`."""
    return [doc.split("<TEXT>", 1)[1].split("</TEXT>", 1)[0] for doc in raw.split("<DOCUMENT>")[1:]
            if re.search(r"<TYPE>(.+)", doc).group(1).strip().startswith(types)]


def tidy_table_row(line):
    """SEC tables are full of empty spacer cells: keep only cells with content."""
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    cells = [c for c in cells if c not in ("", "$", "%") and not c.startswith("---")]
    return "| " + " | ".join(cells) + " |" if cells else ""


def html_to_markdown(html):
    """SEC HTML -> clean Markdown. Tables stay tables, so the LLM can read the figures."""
    soup = BeautifulSoup(html, "html.parser")
    for hidden in soup.find_all("ix:header"):
        hidden.decompose()                                            # hidden XBRL tags: not readable text
    text = markdownify(str(soup), strip=["img"])                      # no images
    lines = [tidy_table_row(l) if l.startswith("|") else l.strip() for l in text.splitlines() if not l.startswith("xml version")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines))                # collapse runs of blank lines


def form4_to_markdown(xml):
    """A Form 4 is XML only: write the insider and each transaction as a readable table."""
    x = BeautifulSoup(xml, "html.parser")                             # html.parser lowercases the tag names
    value = lambda node, tag: (node.find(tag).find("value") or node.find(tag)).text.strip() if node.find(tag) else ""
    role = value(x, "officertitle") or ("director" if value(x, "isdirector") in ("1", "true") else "10% owner or other")
    rows = [f"| {value(t, 'transactiondate')} | {value(t, 'securitytitle')} | "
            f"{FORM4_CODES.get(value(t, 'transactioncode'), value(t, 'transactioncode'))} | "
            f"{'acquired' if value(t, 'transactionacquireddisposedcode') == 'A' else 'disposed'} | "
            f"{value(t, 'transactionshares')} | {value(t, 'transactionpricepershare')} | {value(t, 'sharesownedfollowingtransaction')} |"
            for t in x.find_all(["nonderivativetransaction", "derivativetransaction"])]
    return (f"Insider: {value(x, 'rptownername')} ({role})\n\n"
            "| date | security | transaction | acquired or disposed | shares | price per share | shares owned after |\n"
            + "\n".join(rows))


def voting_recommendations(markdown):
    """From a proxy statement, keep only "Voting Matters and Vote Recommendations": what's on the ballot and how
    the board says to vote. Each company words the heading differently, and some have it twice: keep each one."""
    lines, out, i = markdown.splitlines(), [], 0
    while i < len(lines):
        text = re.sub(r"[*|#​\s]+", " ", lines[i]).strip()       # the line without Markdown and table marks
        if "](#" in lines[i] or len(text) > 100 or not re.search(r"\bvot\w*\b.{0,30}recommendation", text, re.I):
            i += 1                                                    # not a heading (or just a table-of-contents link)
            continue
        out.append(lines[i].replace("​", ""))
        rows = 0
        for i in range(i + 1, min(i + 150, len(lines))):
            line = lines[i].replace("​", "").strip()
            votes = re.search(r"\b(FOR|AGAINST)\b", line)
            if not line or line == "---" or ("](#" in line and not votes):
                continue                                              # blanks, page breaks, navigation links
            if line.startswith("|"):
                if votes or re.search(r"Proposal|Recommend", line):  # proposal rows and table headers, not page footers
                    out.append(line)
                    rows += bool(votes)
            elif rows:
                break                                                 # text after the table: the section is over
            else:
                out.append(line)                                      # intro text before the table
        out.append("")
    return "\n".join(out)


# 1. Download (the SEC asks for a contact email, not credentials)
heading("Download the filings", f"10-Ks for fiscal year {', '.join(map(str, YEARS))}, plus the latest "
        f"{', '.join(OTHER_FORMS)}, for {len(COMPANIES)} companies, into {RAW_DIR}.")
dl = Downloader(SEC_USER_AGENT, os.environ["MY_EMAIL"], DATA_DIR)
for ticker in COMPANIES:
    if not all(y in downloaded_10ks(ticker) for y in YEARS):
        print(f"   + {ticker}: downloading 10-Ks filed since {min(YEARS)} ...")
        dl.get("10-K", ticker, after=f"{min(YEARS)}-01-01")  # a fiscal-year-Y report is filed in Y or early Y+1
    for form, limit in OTHER_FORMS.items():
        if not (RAW_DIR / ticker / form).exists():           # skip forms already downloaded
            print(f"   + {ticker}: downloading the latest {limit} {form} ...")
            dl.get(form, ticker, limit=limit)


# 2. Convert each filing to one Markdown file, with a title line naming company, ticker and form.
#    The 10-K title also carries the fiscal year end: step 5 reads it back (FILING_TITLE in demo_shared_tools.py).
heading("Convert them to Markdown", f"One file per filing, into {FILINGS_DIR}.")
FILINGS_DIR.mkdir(parents=True, exist_ok=True)
for ticker in COMPANIES:
    tenks = downloaded_10ks(ticker)
    for year in YEARS:
        raw = tenks[year].read_text(errors="ignore")
        company = header_value(raw, "COMPANY CONFORMED NAME")
        period = header_value(raw, "CONFORMED PERIOD OF REPORT")      # e.g. 20250927
        title = f"# {company} ({ticker}) Form 10-K, fiscal year ended {period[:4]}-{period[4:6]}-{period[6:]}"
        body = html_to_markdown(documents(raw, "10-K")[0])            # the 10-K itself, not its ~100 exhibits
        (FILINGS_DIR / f"{ticker}_FY{period[:4]}_10-K.md").write_text(title + "\n\n" + body)

    for form in OTHER_FORMS:
        for filing in sorted((RAW_DIR / ticker / form).glob("*/full-submission.txt")):
            raw = filing.read_text(errors="ignore")
            filed = header_value(raw, "FILED AS OF DATE")             # e.g. 20260430
            title = f"# {company} ({ticker}) Form {form}, filed {filed[:4]}-{filed[4:6]}-{filed[6:]}"
            if form == "4":
                body = form4_to_markdown(documents(raw, "4")[0])
            elif form == "DEF 14A":                                   # only the ballot: ~0.5K tokens instead of ~110K
                body = voting_recommendations(html_to_markdown(documents(raw, form)[0]))
            else:                                                     # an 8-K's substance is its press release (EX-99)
                body = "\n\n".join(html_to_markdown(d) for d in documents(raw, form, "EX-99"))
            accession = filing.parent.name[-6:]                       # tells apart filings made on the same day
            (FILINGS_DIR / f"{ticker}_{form.replace(' ', '')}_{filed}_{accession}.md").write_text(title + "\n\n" + body)


# 3. Inspect what AutoGraph will receive
files = sorted(FILINGS_DIR.glob("*.md"))
heading("What step 2 will upload", f"Every file in {FILINGS_DIR}, with an estimate of the LLM's work in step 3.")
print(f"\n  {'file':<36} {'title':<58} {'size':>7} {'~tokens':>9} {'~chunks':>8}")
total_tokens = 0
for f in files:
    text = f.read_text()
    tokens = len(text) // 4                                           # ~4 characters per token
    total_tokens += tokens
    print(f"  {f.name:<36} {text.splitlines()[0][2:60]:<58} {len(text) // 1000:>5} KB {tokens:>9,} {tokens // (CHUNK_TOKENS - 100) + 1:>8}")
print(f"\n  total: {len(files)} files, ~{total_tokens:,} tokens, ~{total_tokens // (CHUNK_TOKENS - 100):,} chunks for the LLM to read in step 3")

# Every 10-K follows the same SEC template (Items 1 to 16)
sample = next(f for f in files if f.name.endswith("_10-K.md"))
lines = sample.read_text().splitlines()
outline = {}
for line in lines:
    if re.match(r"\s*Item\s+\d+[A-C]?\.", line):
        outline.setdefault(line.strip().split(".")[0], line.strip()[:90])  # first of each (the TOC repeats them)
print(f"\nThe SEC template every 10-K follows ({sample.name}):")
print("\n".join(f"  {item}" for item in outline.values()))

row = next((l for l in lines if l.startswith(("| Total net sales", "| Total revenues"))), None)
if row:
    print(f"\nA table row, as the LLM will see it:\n  {row}")

print("\nNext: step 2 uploads these files and builds the corpus graph.  cd ../2_corpus_graph && source _run.sh")
