"""
Step 1 (inspect): look at the 10-K Markdown files that step 2 will upload.

_run.sh first runs ../data/_run.sh, which downloads the fiscal-2025 10-Ks of the
"Magnificent 7" from SEC EDGAR and converts each to one Markdown file in
../data/10k_markdown/. This script then shows what's in them, because what
AutoGraph receives decides what it can build.

    python main.py
"""
import re
from pathlib import Path

FILINGS_DIR = Path(__file__).resolve().parent.parent / "data" / "10k_markdown"
FISCAL_YEAR = "2025"
CHUNK_TOKENS = 1_200  # AutoGraph's chunk size in step 3 (with 100 tokens of overlap)

files = sorted(FILINGS_DIR.glob("*.md"))
if not files:
    raise SystemExit(f"No files in {FILINGS_DIR}. Run:  source _run.sh")

print(f"Files in {FILINGS_DIR}  (step 2 uploads every one of them)\n")
print(f"  {'file':<22} {'company':<26} {'fiscal year ended':<18} {'size':>7} {'~tokens':>9} {'~chunks':>8}")
total_tokens = 0
for f in files:
    text = f.read_text()
    title = text.splitlines()[0]  # step 1 put "# <company> (<ticker>) Form 10-K, fiscal year ended <date>" first
    match = re.match(r"# (.+) \((\w+)\) Form 10-K, fiscal year ended (\S+)", title)
    company, _, year_end = match.groups() if match else ("?", "?", "?")
    tokens = len(text) // 4  # rule of thumb: ~4 characters per token for English
    total_tokens += tokens
    print(f"  {f.name:<22} {company[:26]:<26} {year_end:<18} {len(text) // 1000:>5} KB {tokens:>9,} "
          f"{tokens // (CHUNK_TOKENS - 100) + 1:>8}")
print(f"\n  total: {len(files)} files, ~{total_tokens:,} tokens, ~{total_tokens // (CHUNK_TOKENS - 100):,} chunks "
      "for the LLM to read in step 3")

others = [f.name for f in files if f"_FY{FISCAL_YEAR}_" not in f.name]
if others:
    print(f"\n  ! not fiscal {FISCAL_YEAR}: {', '.join(others)}. Step 2 will upload these too; "
          "delete them first if you don't want them in the graph.")

# Every 10-K has the same skeleton (Items 1 to 16), which is why step 2 will put
# them all in one cluster. Show it for the first file.
sample = files[0]
items = [line.strip() for line in sample.read_text().splitlines() if re.match(r"\s*Item\s+\d+[A-C]?\.", line)]
seen, outline = set(), []
for item in items:  # the table of contents repeats each heading: keep the first
    key = item.split(".")[0]
    if key not in seen:
        seen.add(key)
        outline.append(item[:90])
print(f"\nThe SEC template every 10-K follows ({sample.name}):")
for line in outline:
    print(f"  {line}")

# Tables survive the conversion as Markdown rows, which the LLM can read.
row = next((l for l in sample.read_text().splitlines() if l.startswith("| Total net sales")
            or l.startswith("| Total revenues")), None)
if row:
    print(f"\nA table row, as the LLM will see it:\n  {row}")
print("\nNext: step 2 uploads these files and builds the corpus graph.  cd ../2_corpus_graph && source _run.sh")
