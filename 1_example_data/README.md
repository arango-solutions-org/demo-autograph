# Step 1: get the example data

**Goal:** download the fiscal-2025 annual reports (Form 10-K) of the "Magnificent 7" and turn each one into a clean Markdown file that AutoGraph can read.

```bash
cd demos/autograph/1_example_data
source _run.sh
```

`main.py` checks your settings, downloads the fiscal-2025 10-Ks plus the latest 8-Ks, proxy statement (DEF 14A), insider trades (Form 4) and SC 13Ds, converts each to Markdown, then shows what it produced. This folder holds only code: everything it downloads or writes goes in `../data/`. The files land in `../data/sec_markdown/`, and step 2 uploads every file in that folder.

**First, it checks your settings.** Every step reads them from `autograph/.env`:

- **No `.env` yet** (for example, you skipped step 0): choose to enter the settings right there (Arango URL, username, password, OpenAI API key, email), or to get a `.env` with empty values that you fill in yourself before running `_run.sh` again.
- **A `.env` with values missing:** it asks for just those. Press Enter to skip one and add it later.

Step 1 itself only needs `MY_EMAIL`. This is an SEC requirement, not an Arango one: the SEC asks every program that downloads from EDGAR to identify itself with a contact email ([Accessing EDGAR data](https://www.sec.gov/os/accessing-edgar-data)). The address is sent only to the SEC. Without it, step 1 stops and tells you what to add.

## Why 10-Ks?

A 10-K is the annual report every U.S. public company must file with the SEC. It makes good test data for a knowledge graph:

- **It's rich.** It covers what the company sells, who it competes with, its executives, its risks, lawsuits, regulation and full financial statements: hundreds of pages per company.
- **It's comparable.** Every 10-K follows the same template (Items 1 to 16), so the same questions apply to every company.
- **It's public and real**, unlike most sample data.

## From EDGAR to Markdown

What the SEC's EDGAR system gives you is not a document. It's a `full-submission.txt` of 10 to 20 MB that bundles about 100 files: the 10-K itself (as HTML with embedded XBRL tags), the exhibits, XBRL schemas, and images and spreadsheets encoded as text. `main.py`:

1. downloads that bundle into `../data/sec-edgar-filings/`,
2. keeps only the 10-K, the first document in the bundle,
3. converts its HTML to Markdown, so that **tables stay tables**: the LLM can read `| Total net sales | 416,161 | ...`,
4. removes the empty spacer cells that SEC tables are full of,
5. adds a title line, `# Apple Inc. (AAPL) Form 10-K, fiscal year ended 2025-09-27`.

That title line matters. In step 3, AutoGraph cuts each file into chunks of about 1,200 tokens, and only the first chunk keeps the title. Step 5 also reads the title back, to link financial facts to the right filing.

## What you get

Finally, `main.py` reads the files back and shows what AutoGraph will receive:

```text
  file                   company                    fiscal year ended     size   ~tokens  ~chunks
  AAPL_FY2025_10-K.md    Apple Inc.                 2025-09-27           221 KB    55,403       51
  AMZN_FY2025_10-K.md    AMAZON COM INC             2025-12-31           299 KB    74,910       69
  GOOGL_FY2025_10-K.md   Alphabet Inc.              2025-12-31           366 KB    91,600       84
  META_FY2025_10-K.md    Meta Platforms, Inc.       2025-12-31           537 KB   134,415      123
  MSFT_FY2025_10-K.md    MICROSOFT CORP             2025-06-30           328 KB    82,073       75
  NVDA_FY2025_10-K.md    NVIDIA CORP                2025-01-26           365 KB    91,487       84
  TSLA_FY2025_10-K.md    Tesla, Inc.                2025-12-31           411 KB   102,900       94

  total: 7 files, ~632,788 tokens, ~575 chunks for the LLM to read in step 3
```

Notice the **fiscal years**. "Fiscal 2025" ends when each company's year ends: Microsoft's in June 2025, NVIDIA's in January 2025, Apple's in September, and the rest in December. The comparison across companies is by each company's own fiscal 2025.

The token count is the budget for step 3. At roughly 4 characters per token, the seven reports are about 630,000 tokens, and the LLM reads all of them.

## Try it

- Open `../data/sec_markdown/AAPL_FY2025_10-K.md` and search for `Item 1A`: that's the risk factors section the LLM will read.
- More years: `source _run.sh years=2023,2024` adds two more years per company. **Every file in `sec_markdown/` is uploaded in step 2**, so expect more cost and time in step 3.
- Other companies: edit `COMPANIES` in `main.py`. Any ticker that files 10-Ks works.

**Next:** [step 2](../2_corpus_graph/) uploads these files and builds the corpus graph.
