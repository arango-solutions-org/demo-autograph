# Step 1: get the example data

**Goal:** download the 2025 SEC filings of the "Magnificent 7" (Apple, Amazon, Alphabet, Meta, Microsoft, NVIDIA, Tesla) and turn each one into a clean Markdown file that AutoGraph can read.

```bash
cd demos/autograph/1_example_data
source _run.sh
```

This folder holds only code: everything `main.py` downloads or writes goes in `../data/`. The files land in `../data/sec_markdown/`, and step 2 uploads every file in that folder.

**Settings.** Every step reads them from `autograph/.env`, through `setup.py`. `MY_EMAIL` and `OPENAI_API_KEY` are required; any Arango setting left out defaults to step 0's local install.

Step 1 itself only needs `MY_EMAIL`. This is an SEC requirement, not an Arango one: the SEC asks every program that downloads from EDGAR to identify itself with a contact email ([Accessing EDGAR data](https://www.sec.gov/os/accessing-edgar-data)). The address is sent only to the SEC.

## The filings

Every form is handled the same way: for each year in `YEARS`, the newest N filings of each form in `FORMS` that **report on** that year.

| Form | What it is | Per company, per year |
|---|---|---|
| **10-K** | annual report: business, competitors, risks, financial statements | 1 |
| **8-K** | material events: earnings releases, leadership changes, deals | 5 |
| **DEF 14A** | proxy statement; we keep only its ballot: the proposals and the board's FOR/AGAINST recommendation | 1 |
| **4** | an insider's trade: who, what, how many shares, at what price | 5 |

A filing reports on the year of its **period of report** in the SEC header: a 10-K's fiscal year end, an 8-K's event date, a Form 4's trade date, a proxy's meeting date (or the filing date if there is none). So `YEARS = [2025]` gives every company's **fiscal-2025** 10-K, even though Amazon, Alphabet, Meta and Tesla filed theirs in early 2026.

EDGAR can only filter by filing date, so `main.py` downloads each form filed from January of the year to April of the next, then picks by period.

## From EDGAR to Markdown

What EDGAR gives you is not a document. It's a `full-submission.txt` that bundles the filing with its exhibits, XBRL data, and images encoded as text (10 to 20 MB for a 10-K). For each filing, `main.py`:

1. keeps the filing's own document, plus any press release (`EX-99`) attached to it,
2. converts its HTML to Markdown, so that **tables stay tables**: the LLM can read `| Total net sales | 416,161 | ...`,
3. tidies it per form, so every file reads well: empty table cells removed, a Form 4's XML turned into a table of trades, a proxy cut down to its ballot,
4. adds a title line: `# Apple Inc. (AAPL) Form 10-K, period of report 2025-09-27, filed 2025-10-31`.

The title line tells the LLM whose filing each file is. Step 5 also reads the 10-K titles back, to link financial figures to the right report.

## What you get

`main.py` then reads the files back and shows what AutoGraph will receive (abbreviated):

```text
  file                                 title                                                         size   ~tokens  ~chunks
  AAPL_10-K_2025-09-27_000079.md       Apple Inc. (AAPL) Form 10-K, period of report 2025-09-27,    221 KB    55,408       51
  AAPL_4_2025-10-15_000008.md          Apple Inc. (AAPL) Form 4, period of report 2025-10-15, fil     0 KB       246        1
  AAPL_8-K_2025-10-30_000077.md        Apple Inc. (AAPL) Form 8-K, period of report 2025-10-30, f    18 KB     4,586        5
  AAPL_DEF14A_2025-02-25_000008.md     Apple Inc. (AAPL) Form DEF 14A, period of report 2025-02-2     6 KB     1,565        2
  ...
  NVDA_10-K_2025-01-26_000023.md       NVIDIA CORP (NVDA) Form 10-K, period of report 2025-01-26,   365 KB    91,491       84
  TSLA_10-K_2025-12-31_003952.md       Tesla, Inc. (TSLA) Form 10-K, period of report 2025-12-31,   411 KB   102,905       94

  total: 82 files, ~849,899 tokens, ~772 chunks for the LLM to read in step 3
```

- **The 10-Ks are most of the work:** seven files, about 630,000 of the 850,000 tokens. The 8-Ks add about 200,000; the proxies and Form 4s are small.
- **"Fiscal 2025" ends when each company's year ends:** Microsoft's in June 2025, NVIDIA's in January 2025, Apple's in September, and the rest in December.
- **The token count is the budget for step 3.** At roughly 4 characters per token, the LLM reads all of it.

## Try it

- Open `../data/sec_markdown/AAPL_10-K_2025-09-27_000079.md` and search for `Item 1A`: that's the risk factors section the LLM will read.
- More years: add them to `YEARS` in `main.py` (e.g. `[2024, 2025]`); every form gets them. Every file in `sec_markdown/` is uploaded in step 2, so expect more cost and time in step 3.
- Other forms or counts: edit `FORMS`. Other companies: edit `COMPANIES`.

**Next:** [step 2](../2_corpus_graph/) uploads these files and builds the corpus graph.
