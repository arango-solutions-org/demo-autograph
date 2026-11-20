"""
Step 1: get the EXAMPLE DATA: SEC filings of the "Magnificent 7".

Downloads each company's filings from SEC EDGAR, converts each one to a clean Markdown file,
then shows what's in those files. Every form is handled the same way: for each year in YEARS,
the newest N filings of each form in FORMS that report on that year.

Everything it writes goes in ../data/:
    ../data/sec-edgar-filings/   raw downloads (the full SEC submission of each filing)
    ../data/sec_markdown/        one .md file per filing  <- step 2 uploads these
"""
# The sec-edgar-downloader package is a thin wrapper around the SEC's own EDGAR API.
import re, sys, fupi
from bs4 import BeautifulSoup
from markdownify import markdownify
from sec_edgar_downloader import Downloader
import setup as my  # demo settings, and your settings from .env

COMPANIES = ["MSFT", "AAPL", "GOOGL", "AMZN", "META", "TSLA", "NVDA"]
YEARS = [2025]         # the years the filings report on (their "period of report"); add more (e.g. 2024) for a bigger graph
FORMS = {              # form: how many to keep per company, per year (the newest ones)
    "10-K": 1,         # annual report: business, risks, financial statements
    "8-K": 5,          # material events (M&A, leadership changes, earnings releases)
    "DEF 14A": 1,      # proxy statement: we keep only its ballot (proposals + the board's FOR/AGAINST recommendation)
    "4": 5,            # insider transactions (small XML files)
}
FORM4_CODES = {"P": "open-market purchase", "S": "open-market sale", "A": "grant or award", "M": "option exercise",
               "F": "shares withheld for tax", "G": "gift", "C": "conversion"}  # Form 4 transaction codes, in words
RAW_DIR = my.DATA_DIR / "sec-edgar-filings"  # the downloader names this subfolder itself
sys.setrecursionlimit(50_000)             # some proxy statements (DEF 14A) nest their HTML very deeply
CHUNK_TOKENS = 1_200                      # AutoGraph's chunk size in step 3 (100 tokens overlap)


def header_date(raw, field):
    """A date from the SEC header as YYYY-MM-DD, or None if the filing doesn't have that field."""
    found = re.search(rf"{field}:\s*(\d{{8}})", raw[:5000])
    return f"{found[1][:4]}-{found[1][4:6]}-{found[1][6:]}" if found else None


def filings(ticker, form, year):
    """The downloaded filings of one form that report on `year`, newest first: [(period, filed, full-submission.txt)].
    A filing's period is its "period of report" (a 10-K's fiscal year end, an 8-K's event date, a Form 4's trade date),
    or its filing date if it has none."""
    found = []
    for f in (RAW_DIR / ticker / form).glob("*/full-submission.txt"):
        raw = f.read_text(errors="ignore")[:5000]                     # the header is at the top
        filed = header_date(raw, "FILED AS OF DATE")
        period = header_date(raw, "CONFORMED PERIOD OF REPORT") or filed
        if period.startswith(str(year)):
            found.append((period, filed, f))
    return sorted(found, key=lambda x: x[1], reverse=True)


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


# 1. Download. EDGAR can only filter by filing date, so fetch everything filed from January of the year to
#    April of the next (a December year-end 10-K is filed by early March), then pick by period in step 2.
my.heading("Download the filings", f"{', '.join(f'{n} {form}' for form, n in FORMS.items())} per company, "
           f"reporting on {', '.join(map(str, YEARS))}, into {RAW_DIR}.")
dl = Downloader(my.SEC_USER_AGENT, my.MY_EMAIL, my.DATA_DIR)  # the SEC asks for a contact email, not credentials
for ticker in COMPANIES:
    for form, n in FORMS.items():
        for year in YEARS:
            if len(filings(ticker, form, year)) < n:                  # skip what's already downloaded
                print(f"   + {ticker}: downloading {form} filed {year}-01-01 to {year + 1}-04-30 ...")
                dl.get(form, ticker, after=f"{year}-01-01", before=f"{year + 1}-04-30")


# 2. Convert the newest N of each form and year to one Markdown file each, with a title line naming the
#    company, ticker, form and dates. Step 5 reads the 10-K titles back (FILING_TITLE in step 5).
my.heading("Convert them to Markdown", f"One file per filing, into {my.FILINGS_DIR}.")
my.FILINGS_DIR.mkdir(parents=True, exist_ok=True)
for old in my.FILINGS_DIR.glob("*.md"):
    old.unlink()                                                      # start clean: the folder holds exactly this selection
for ticker in COMPANIES:
    for form, n in FORMS.items():
        for year in YEARS:
            for period, filed, filing in filings(ticker, form, year)[:n]:
                raw = filing.read_text(errors="ignore")
                company = re.search(r"(?:ISSUER|SUBJECT COMPANY|FILER):.*?COMPANY CONFORMED NAME:\s*([^\n]+)", raw, re.S)[1].strip()
                title = f"# {company} ({ticker}) Form {form}, period of report {period}, filed {filed}"
                if form == "4":                                       # per-form clean-up, to get readable text
                    body = form4_to_markdown(documents(raw, "4")[0])
                elif form == "DEF 14A":                               # only the ballot: ~0.5K tokens instead of ~110K
                    body = voting_recommendations(html_to_markdown(documents(raw, form)[0]))
                else:                                                 # the filing itself, plus any press release (EX-99)
                    body = "\n\n".join(html_to_markdown(d) for d in documents(raw, form, "EX-99"))
                name = f"{ticker}_{form.replace(' ', '')}_{period}_{filing.parent.name[-6:]}.md"  # accession: tells same-day filings apart
                (my.FILINGS_DIR / name).write_text(title + "\n\n" + body)


# 3. Inspect what AutoGraph will receive
files = sorted(my.FILINGS_DIR.glob("*.md"))
my.heading("What step 2 will upload", f"Every file in {my.FILINGS_DIR}, with an estimate of the LLM's work in step 3.")
print(f"\n  {'file':<36} {'title':<58} {'size':>7} {'~tokens':>9} {'~chunks':>8}")
total_tokens = 0
for f in files:
    text = f.read_text()
    tokens = len(text) // 4                                           # ~4 characters per token
    total_tokens += tokens
    print(f"  {f.name:<36} {text.splitlines()[0][2:60]:<58} {len(text) // 1000:>5} KB {tokens:>9,} {tokens // (CHUNK_TOKENS - 100) + 1:>8}")
print(f"\n  total: {len(files)} files, ~{total_tokens:,} tokens, ~{total_tokens // (CHUNK_TOKENS - 100):,} chunks for the LLM to read in step 3")

# Every 10-K follows the same SEC template (Items 1 to 16)
sample = next(f for f in files if "_10-K_" in f.name)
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
