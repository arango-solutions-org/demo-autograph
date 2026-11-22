# From SEC Filings to a Knowledge Graph with Arango AutoGraph

*A step-by-step guide: turn the 2025 SEC filings of the "Magnificent 7" (Apple, Amazon, Alphabet, Meta, Microsoft, NVIDIA, Tesla) into a knowledge graph that people and LLMs can ask questions of.*

You will start from seven public documents and end with:

- a **corpus graph**: a map of the documents, saying which are alike and how each group should be processed,
- a **knowledge graph**: about 16,000 companies, products, people, risks and figures, and the relationships between them, extracted from the text by an LLM,
- a **retriever**: a service that answers questions from that graph,
- a **custom retriever**: your own search recipe, which answers "how much" questions exactly, from structured financial data that lives in the same graph.

You don't write extraction prompts, chunking code or a vector pipeline. **AutoGraph** and **AutoRAG**, part of the Arango AI Suite, do that work, and every result lands in ordinary ArangoDB collections you can query with AQL.

![The steps](docs/images/pipeline.png)

| Step | Folder | What you do | Time |
|---|---|---|---|
| 0 | [`0_optional_docker`](0_optional_docker/) | *Optional.* Install the platform on your laptop with Docker and kind. | ~10 min |
| 1 | [`1_example_data`](1_example_data/) | Download the seven 10-K reports and convert them to Markdown. | ~1 min |
| 2 | [`2_corpus_graph`](2_corpus_graph/) | Upload them, build the corpus graph, review and correct AutoGraph's plan. | ~1–5 min |
| 3 | [`3_knowledge_graph`](3_knowledge_graph/) | Have the LLM turn the text into a knowledge graph. | about 1 hour |
| 4 | [`4_base_retriever`](4_base_retriever/) | Deploy the built-in retriever and ask it questions. | ~3 min |
| 5 | [`5_custom_retriever`](5_custom_retriever/) | Add a custom retriever for exact financial figures. | ~1 min |
| 6 | [`6_teardown`](6_teardown/) | Remove everything, so nothing keeps running. | ~1 min |

## Contents

- [Before you start](#before-you-start)
- [What runs where](#what-runs-where): the platform, its containers, and why the AI services are separate
- [The big idea: two graphs](#the-big-idea-two-graphs-not-one)
- [Step 0 · Optional: run the platform locally](#step-0--optional-run-the-platform-locally)
- [Step 1 · Get the example data](#step-1--get-the-example-data)
- [Step 2 · Build the corpus graph, and correct it](#step-2--build-the-corpus-graph-and-correct-it)
- [Step 3 · Build the knowledge graph](#step-3--build-the-knowledge-graph)
- [Step 4 · Ask questions with the built-in retriever](#step-4--ask-questions-with-the-built-in-retriever)
- [Step 5 · Add a custom retriever](#step-5--add-a-custom-retriever-for-exact-figures)
- [Step 6 · Tear it all down](#step-6--tear-it-all-down)
- [Glossary](#glossary) · [Costs](#what-it-costs) · [Files](#files) · [Learn more](#learn-more)

---

## Before you start

**You need**
- an **Arango Contextual Data Platform** with the AI Suite. If you don't have one, [step 0](#step-0--optional-run-the-platform-locally) installs it on your laptop.
- for a local install (step 0), an **Arango license key** for the free Developer Edition (no credit card). Get one at [arango.ai/arango-developer-edition](https://arango.ai/arango-developer-edition/); it arrives by email, so request it before you start.
- an **OpenAI API key**: AutoGraph and the retriever call OpenAI's models with it,
- **Python 3.12+** and `bash` or `zsh`.
- **your email address**, for the SEC. See below.

**Your credentials go in `autograph/.env`.** `setup.py` reads it for every step. Step 0 writes the local platform's settings there, with empty `OPENAI_API_KEY` and `MY_EMAIL` lines: **fill in those two yourself, both are required.** Any Arango setting left out defaults to step 0's local install. It looks like this:

```bash
ARANGO_URL=https://<your-deployment>:8529
ARANGO_USERNAME=root
ARANGO_PASSWORD=...
OPENAI_API_KEY=sk-...
# your email, for the SEC (not Arango): see "Your email for the SEC" below
MY_EMAIL=you@example.com
```

**Your email for the SEC.** This is an SEC requirement, not an Arango one. The 10-K filings
(step 1) and the financial figures (step 5) come from SEC EDGAR. The SEC asks every program
that downloads from it to identify itself with a contact email in its `User-Agent` header (see
[Accessing EDGAR data](https://www.sec.gov/os/accessing-edgar-data)). Set yours as `MY_EMAIL`.
It's sent only to the SEC, never to Arango or OpenAI. Steps 1 and 5 stop with a message if
it's missing.

**Run a step** by going into its folder and *sourcing* its `_run.sh`:

```bash
cd autograph/2_corpus_graph
source _run.sh
```

Three conventions hold for every step:

- **`source`, not `bash`.** It leaves you in the activated Python environment, so you can carry on with `python main.py ...` afterwards.
- **One shared environment.** The first `_run.sh` creates `autograph/venv` and installs the demo's single `requirements.txt` (at the top of the demo folder) into it. Later steps reinstall only if that file has changed.
- **Start each run with a teardown.** Step 6 removes everything the demo created; steps 1 to 5 then build it fresh. Re-running a single step mostly works (step 2, for example, adds to the corpus graph it already built), but a teardown gives a clean, predictable run.

Each step's `main.py` reads top to bottom. The settings every step shares (database and project names, the models, your settings from `.env`) and two output helpers live once in [`setup.py`](setup.py), at the top of the demo folder. Each step does `import setup as my` and uses `my.ARANGO_DB_NAME`, `my.ARANGO_URL` and so on. All the Arango code (connecting, every SDK call and AQL query) is in the step's own `main.py`, so you see it where it runs.

---

## What runs where

Before the steps, it helps to see where things happen. **Your laptop only runs short Python scripts.** All the real work happens on the platform, a Kubernetes cluster, and the scripts reach it through **one URL**:

![What runs where](docs/images/architecture.png)

The platform has two kinds of parts.

**Always running**, part of the platform itself:

| Part | What it does | In this demo |
|---|---|---|
| **ArangoDB** | The database. Every result of every step is stored here as ordinary collections and graphs. | database `demo_sec_filing` |
| **Control plane** (ACP) | Keeps the list of AI projects, stores secrets encrypted, and starts and stops the AI services. | project `sec_filings`, secret profile `openai_demo` |
| **File Manager** | Stores uploaded files, organized by *scope* (a path of labels). Files live here, **not** in the database. | the seven `.md` files, scope `[sec_filings, sec_filings]` |
| **Gateway** | Routes each request to the right part, so everything sits behind one URL and port. | `/_db/...` → database, `/autograph/<id>/...` and `/graphrag/retriever/<id>/...` → services |

**Started per project.** The demo starts them, and step 6 stops them. Each is a container (a Kubernetes *pod*):

| Service | What lives in it | What does *not* |
|---|---|---|
| **AutoGraph** (steps 2–3) | The graph-building code: file parsing, document embedding, similarity search, clustering, the strategizer, and the orchestrator that runs imports. Its configuration: the chat and embedding models, and the ID of the secret profile holding the key. | The data. It reads files from the File Manager and writes everything it builds to ArangoDB. |
| **Importers** (step 3 only) | Short-lived workers, one per partition, started by AutoGraph to have the LLM read every chunk of text. They stop when the import is done. | Same: they write straight to ArangoDB. |
| **Retriever**, a.k.a. AutoRAG (steps 4–5) | The question-answering code: it embeds the question, runs the search you ask for (LOCAL, GLOBAL, UNIFIED or a custom recipe), traverses the graph, and has the chat model write the answer. Its configuration: which project and database, which models, and the secret profile ID. | Again, the data. The graph, the custom retriever recipes (`Tools`), the log of every question (`sec_filings_Runs`) and the answer cache (`CachedResponses`) are all collections in ArangoDB. |

### Why are the AI services separate containers?

Because their job is nothing like the database's:

- **They spend their time waiting on LLMs.** One answer takes several calls to OpenAI, each lasting seconds. Building the graph takes thousands. That work is slow, network-bound and full of retries. In its own containers, it can't slow down the database, which keeps serving queries.
- **They come and go; the data stays.** A retriever holds no data, so you can deploy, undeploy or replace it without touching the graph. You could undeploy it tonight and redeploy it tomorrow against the same graph.
- **You can run several, each configured differently.** A project can have several retrievers, for example one on a cheap model and one on a strong one, all reading the same graph.
- **Kubernetes is how the platform runs everything.** The database, the control plane and the File Manager are pods too. Each AI service is one more pod, started on demand by the control plane.

The practical consequence: **work runs on the platform, not on your laptop.** If you stop a step's script while AutoGraph is importing, the import keeps going.

---

## The big idea: two graphs, not one

AutoGraph builds **two** graphs, one after the other.

| | **Corpus graph** (step 2) | **Knowledge graph** (step 3) |
|---|---|---|
| Analogy | the **map**: which documents are about similar things | the **territory**: who does what, with whom, how much |
| Nodes | *documents* and *clusters* of documents | *entities* (NVIDIA, MICROSOFT 365 COPILOT), *chunks* of text, *communities* |
| Built by | embeddings and clustering: one vector per document | an LLM reading every ~1,200-token chunk |
| Cost | cheap | the expensive part |
| Answers | "which documents belong together, and how should each group be processed?" | "what do the documents say?" |

**Why build the map first?** In a real corpus of thousands of contracts, tickets or papers, the documents are not all alike. The map lets AutoGraph:

1. **split the work** into independent *partitions*, one per cluster, imported in parallel,
2. **tailor the extraction**, proposing entity types that suit each cluster,
3. **spend money where it matters**: a full knowledge graph for rich clusters, vectors only for thin ones.

The map is also where **you** step in. In step 2 you review the plan and correct it *before* step 3 spends money on it.

![The two graphs and how they connect](docs/images/two_graphs.png)

The two graphs share **no edge**. They're joined by a value: every knowledge-graph row carries a `partition_id` naming the strategy (in the corpus graph) that produced it. That keeps partitions independent, so AutoGraph can re-import one without touching the others.

---

## Step 0 · Optional: run the platform locally

**Skip this step if you already have a platform with the AI Suite.** Put its URL and credentials in `.env` (see [Before you start](#before-you-start)), then go to [step 1](#step-1--get-the-example-data).

Otherwise, Arango's official installer sets up a complete local platform in about 10 minutes, most of it spent downloading container images.

```bash
cd autograph/0_optional_docker
export ARANGO_LICENSE_KEY=...      # optional: otherwise _run.sh asks for it
source _run.sh
```

`_run.sh` does four things:

1. **Checks your machine** (`python main.py check`).
2. **Asks, then runs the installer** from `releases.license.arango.ai`. It's the same command as in Arango's [quick start](https://docs.arango.ai/get-started/). Without `ARANGO_LICENSE_KEY` set, it first points you to the free [Developer Edition page](https://arango.ai/arango-developer-edition/) and asks for your key.
3. **Asks `Start the port-forwarding now? [Y/n]`**. The port-forward runs in the background so the platform answers at `https://127.0.0.1:8529`; `_run.sh` reports its PID and how to stop it and start it again.
4. **Verifies** that the database and the AI Suite answer (`python main.py verify`), and saves the local platform's settings to `demos/autograph/.env` if they aren't there yet. (The installer's defaults are saved straight after the install too, so the file exists even if you skip the port-forward.) At the end it asks for your `OPENAI_API_KEY` and `MY_EMAIL` if `.env` doesn't have them yet, and saves them there. Press Enter to skip and edit `.env` yourself instead.

**What you need**

| | |
|---|---|
| **Docker** | Docker Desktop on macOS, Docker Engine on Linux, with at least 4 CPUs and 8 GB of memory (Docker Desktop → Settings → Resources) |
| **Disk** | 50 GB free: the images are large |
| **License key** | free, from the [Developer Edition page](https://arango.ai/arango-developer-edition/) (no credit card) |
| **kubectl, helm, kind** | installed by the installer if missing (with Homebrew on macOS) |

The check, on a machine that already has a local platform:

```text
Checking this machine (Darwin arm64):
  ok    Docker is installed
  ok    Docker is running
  ok    Docker has 8 CPUs (needs 4+)
  ok    Docker has 11.7 GB of memory (needs 8+)
  ok    75 GB of free disk (needs 50+, mostly container images)
  ok    kubectl: installed
  ok    helm: installed
  ok    kind: installed
  NOTE  kubectl points at a running cluster, `kind-arango-platform`: the installer will install INTO it.
```

**What the installer builds.** You don't need Kubernetes skills, but it helps to know what's there:

- a **kind cluster** named `arango-platform`: a whole Kubernetes cluster running inside Docker containers on your laptop,
- a namespace `arango` holding everything below, with your license in a Kubernetes secret,
- the **ArangoDB Kubernetes Operator**, which creates and manages the database,
- **ArangoDB** in single-server mode, plus object storage for the File Manager,
- the platform: control plane, File Manager, web UI, and what AutoGraph and the retrievers need. The installer leaves out GraphML, MLflow, Grafana and Prometheus to save resources.

The services the demo starts later become more pods in the same namespace. Watch them appear with `kubectl get pods -n arango -w`.

**After installing.** The web UI is at **https://127.0.0.1:8529/ui/**. Log in as `root` with password `test`, local-only defaults, and accept the self-signed certificate warning. For the same reason, the demo skips certificate checks for a `127.0.0.1` URL. Step 0 writes these lines for you; add your OpenAI key and email:

```bash
ARANGO_URL=https://127.0.0.1:8529
ARANGO_USERNAME=root
ARANGO_PASSWORD=test
OPENAI_API_KEY=sk-...
MY_EMAIL=you@example.com   # for the SEC, not Arango (see "Before you start")
```

> **Watch out**
> - **The port-forward is what connects `127.0.0.1:8529` to the cluster**, and it stops when you close the terminal or restart. Step 0 starts it in the background. If the demo can't connect, restart it: `cd 0_optional_docker && source _run.sh port-forward`
> - **The installer installs into whatever cluster `kubectl` points at**, if that cluster answers. Only when none answers does it create the kind cluster. `main.py check` tells you which case you're in.
> - If something fails, read `~/.arango-install.log`.
> - We tested `check` and `verify` against a running local platform, but didn't re-run the installer itself. If it behaves differently, follow Arango's quick-start page.

---

## Step 1 · Get the example data

**Goal:** download the 2025 SEC filings of the Magnificent 7 and turn each into one clean Markdown file.

```bash
cd autograph/1_example_data
source _run.sh
```

The files land in `data/sec_markdown/`, and **step 2 uploads every file in that folder**. The downloader needs `MY_EMAIL` from `.env`. The SEC, not Arango, requires a contact email from everyone who downloads from EDGAR (see [Before you start](#before-you-start)).

### The filings

Every form is handled the same way: for each year in `YEARS`, the newest N filings of each form in `FORMS` that **report on** that year.

| Form | What it is | Per company, per year |
|---|---|---|
| **10-K** | annual report: business, competitors, risks, financial statements | 1 |
| **8-K** | material events: earnings releases, leadership changes, deals | 5 |
| **DEF 14A** | proxy statement; we keep only its ballot: the proposals and the board's FOR/AGAINST recommendation | 1 |
| **4** | an insider's trade: who, what, how many shares, at what price | 5 |

A filing reports on the year of its **period of report** in the SEC header: a 10-K's fiscal year end, an 8-K's event date, a Form 4's trade date, a proxy's meeting date (or the filing date if there is none). So `YEARS = [2025]` gives every company's fiscal-2025 10-K, even though Amazon, Alphabet, Meta and Tesla filed theirs in early 2026. EDGAR can only filter by filing date, so step 1 downloads each form filed from January of the year to April of the next, then picks by period.

Together they make good test data for a knowledge graph: rich (products, competitors, executives, risks, deals, votes, trades), comparable (every company files the same forms), and public and real.

### From EDGAR to Markdown

What EDGAR gives you is not a document. It's a `full-submission.txt` that bundles the filing with its exhibits, XBRL data, and images encoded as text (10 to 20 MB for a 10-K). For each filing, step 1:

1. keeps the filing's own document, plus any press release (`EX-99`) attached to it,
2. converts its HTML to Markdown, so **tables stay tables**: the LLM can read `| Total net sales | 416,161 | ...`,
3. tidies it per form: empty table cells removed, a Form 4's XML turned into a table of trades, a proxy cut down to its ballot,
4. adds a title line: `# Apple Inc. (AAPL) Form 10-K, period of report 2025-09-27, filed 2025-10-31`.

The title line tells the LLM whose filing each file is, and step 5 reads the 10-K titles back to link financial figures to the right report.

### What you get

```text
  file                                 title                                                         size   ~tokens  ~chunks
  AAPL_10-K_2025-09-27_000079.md       Apple Inc. (AAPL) Form 10-K, period of report 2025-09-27,    221 KB    55,408       51
  AAPL_4_2025-10-15_000008.md          Apple Inc. (AAPL) Form 4, period of report 2025-10-15, fil     0 KB       246        1
  AAPL_8-K_2025-10-30_000077.md        Apple Inc. (AAPL) Form 8-K, period of report 2025-10-30, f    18 KB     4,586        5
  AAPL_DEF14A_2025-02-25_000008.md     Apple Inc. (AAPL) Form DEF 14A, period of report 2025-02-2     6 KB     1,565        2
  ...
  TSLA_10-K_2025-12-31_003952.md       Tesla, Inc. (TSLA) Form 10-K, period of report 2025-12-31,   411 KB   102,905       94

  total: 82 files, ~849,899 tokens, ~772 chunks for the LLM to read in step 3

A table row, as the LLM will see it:
  | Total net sales | 416,161 | 6 | 391,035 | 2 | 383,285 |
```

Things to notice:

- **The token count is the budget for step 3.** The LLM reads all ~850,000 tokens: about 630,000 from the seven 10-Ks, 200,000 from the 8-Ks, and little from the proxies and Form 4s.
- **"Fiscal 2025" ends when each company's year ends:** Microsoft's in June 2025, NVIDIA's in January 2025, Apple's in September, and the rest in December.

> **Try it:** add years to `YEARS` in `1_example_data/main.py` (e.g. `[2024, 2025]`); every form gets them, and step 2 uploads them too, with matching cost and time in step 3. Edit `FORMS` for other forms or counts, and `COMPANIES` for other companies.

---

## Step 2 · Build the corpus graph, and correct it

**Goal:** get the seven files onto the platform, let AutoGraph build the **corpus graph**, then review its plan and **correct it** before step 3 spends money on it.

```bash
cd autograph/2_corpus_graph
source _run.sh            # build (or check) everything, then print the review
```

It takes about a minute, more if the platform has to download the AutoGraph image first. `main.py` does eight things, in order.

### 2.1 Create the database

```python
sys_db.create_database("demo_sec_filing")
```

A **database** is ArangoDB's unit of isolation. Collections, graphs, permissions and AI Suite projects all live inside one. Only the `_system` database can create others. Everything the demo builds goes into `demo_sec_filing`, so step 6 can remove it in one go.

### 2.2 Create the AI Suite project

```python
ai.project.create(project_name="sec_filings", project_type="autograph", ...)
```

A **project** is the AI Suite's container for one knowledge base: its files, services and the collections they write. Every collection it creates is named `sec_filings_...`, so several projects can share one database. `ai` is the SDK client (`ArangoAIClient`): it signs in, keeps a token fresh, and is bound to our database.

### 2.3 Store the OpenAI key as a secret profile

```python
ai.secret_profile.create(name="openai_demo", secret=my.OPENAI_API_KEY, provider="openai")
```

The AI services call OpenAI **from inside the platform**, not from your laptop. You send the key once to the control plane, which stores it encrypted and returns a **profile ID**. From then on, services are told "use profile X". The key never travels again, and you can rotate it in one place.

### 2.4 Upload the filings

```python
ai.files.upload_files(files[i:i + 100], scope=["sec_filings", "sec_filings"])   # in batches: at most 100 files per request
```

Files go to the **File Manager** under a **scope**: a path of labels, here `[project, category]`. The **category**, `sec_filings`, is how AutoGraph finds them ("build category `sec_filings`"). A project can hold several categories, say contracts next to tickets, and each becomes its own corpus *module*. Uploading an existing name stores a *new version*, so the step uploads only names the project doesn't list yet.

### 2.5 Deploy the AutoGraph service

```python
project.autograph.deploy(chat_model="gpt-5.4-mini", embedding_model="text-embedding-3-small",
                         chat_secret_profile_id=..., embedding_secret_profile_id=..., ...)
```

The control plane starts the AutoGraph pod for this project, and the step waits for its health check. **The embedding model chosen here is used everywhere afterwards.** It turns documents, chunks and later your questions into vectors, and vectors from different models can't be compared.

### 2.6 Build the corpus graph

```python
project.autograph.corpus_build(["sec_filings"], incremental=db.has_collection("sec_filings_sources"))
```

AutoGraph:
1. embeds each whole document as one 512-dimension vector,
2. finds each document's most similar documents with a **hybrid** search: vector similarity (*semantic*) fused with keyword matching (*lexical*, BM25) by Reciprocal Rank Fusion. Each pair becomes a `SIMILAR_TO` edge.
3. runs community detection on those edges to group the documents into **clusters**.

`incremental` is `True` when a corpus graph already exists (its `sec_filings_sources` collection is there): AutoGraph then keeps what's built and adds or updates the category's files. On the first run, after a teardown, it's `False`: a fresh build.

### 2.7 Choose a strategy per cluster, then correct it

```python
project.autograph.strategize(["sec_filings"])
```

The **strategizer** has an LLM read each cluster and write a **strategy** for it, one document in `sec_filings_rags`:

- `FullGraphRAG` (extract a full knowledge graph) or `VectorRAG` (chunks and vectors only: cheaper, no graph),
- the **entity types** worth extracting: the *ontology*.

**This is where you step in.** Here is what the strategizer proposed in three runs on the same 10-Ks:

| run | proposed entity types |
|---|---|
| 1 | FINANCIAL_STATEMENT, ACCOUNTING_POLICY, FINANCIAL_ASSET, INVENTORY, VARIABLE_INTEREST_ENTITY, AUDIT_OPINION, ... |
| 2 | TAX_RATE, TAX_CREDIT, TAX_ASSET, VALUATION_ALLOWANCE, CASH_AND_CASH_EQUIVALENTS, OPERATING_CASH_FLOW, ... |
| 3 | ADVERTISING_METRIC, ADVERTISING_REVENUE, SUBSCRIPTION_SERVICE, CLOUD_SERVICE, DEVICE_PRODUCT, ... |

Each is a fair reading of *some* part of a 10-K, because the strategizer samples the text and half a 10-K is financial statements. None includes COMPANY or PERSON, and none is stable from run to run. A graph built on run 1's types could not answer "who does NVIDIA compete with?".

The strategy is only a **proposal**, stored in the database before any extraction money is spent. `main.py` replaces the entity types with a list that matches the questions we want to ask:

```python
ENTITY_TYPES = ["COMPANY", "PERSON", "PRODUCT", "TECHNOLOGY", "BUSINESS_SEGMENT", "MARKET",
                "RISK_FACTOR", "REGULATION", "LEGAL_PROCEEDING", "LOCATION", "FINANCIAL_METRIC",
                "STRATEGIC_INITIATIVE"]
```

The SDK has no call for this yet, so `main.py` uses AutoGraph's REST endpoint, `PATCH <autograph>/v1/rag-strategizer/strategy/<cluster_id>`, through the SDK's signed-in connection. It answers `409` while an import is running.

The lesson goes beyond 10-Ks. **Automatic ontology design gets you started, but you know your questions**, and AutoGraph lets you put that knowledge in before the expensive step.

### 2.8 Review

Everything above is ordinary ArangoDB data, so the review is a few AQL queries. The output looks like this (file names, clusters and counts depend on your run):

```text
Documents (sources) and their cluster (domain):
  AAPL_10-K_2025-09-27_000079.md  ->  cluster_sec=ufilings_sec=ufilings_<n>  (512-dim embedding)
  AAPL_4_2025-10-15_000008.md     ->  cluster_sec=ufilings_sec=ufilings_<n>  (512-dim embedding)
  ...

Most similar pairs (SIMILAR_TO, by fused rank score):
  <file> ~ <file>  semantic rank 1, lexical rank 1
  ...

Strategy per cluster (rags):
  sec=ufilings_sec=ufilings_<n>_a: FullGraphRAG, <docs> docs
    entity types: ...
  sec=ufilings_sec=ufilings_<n>_a: VectorRAG, <docs> docs
```

![The corpus graph](docs/images/corpus_graph.png)

How to read it:

- **Several clusters.** Similar documents land together: the seven 10-Ks follow the same SEC template, the earnings-release 8-Ks look alike, and the two-row Form 4 trade tables look nothing like either. Each cluster gets its own strategy. (With the seven 10-Ks alone, AutoGraph found a single cluster.)
- **The strategies differ.** Expect `FullGraphRAG` for clusters of long, rich documents such as the 10-Ks, and possibly `VectorRAG` for short, uniform ones such as the Form 4s.
- **`=u` is an escaped underscore.** Partition IDs use `_` as a separator, so `sec_filings` becomes `sec=ufilings`. Read `sec=ufilings_sec=ufilings_0_a` as "project `sec_filings`, category `sec_filings`, cluster 0".

To see it yourself, open the web UI → database `demo_sec_filing` → **Graphs** → `sec_filings_CorpusGraph`.

| Collection | Kind | One per... |
|---|---|---|
| `sec_filings_sources` | node | uploaded file: text, filename, embedding |
| `sec_filings_domains` | node | cluster, with its `members` |
| `sec_filings_modules` | node | category |
| `sec_filings_rags` | node | cluster: the strategy (`strategy_type`, `entity_types`, chunk size, import status) |
| `sec_filings_similarities` | edge | similar pair: `SIMILAR_TO`, with `semantic_rank`, `lexical_rank`, `rrf_score` |
| `sec_filings_corpus_relations` | edge | membership: `IN_DOMAIN` (file → cluster), `HAS_CLUSTER` (module → cluster), `INGESTED_AS` (cluster → strategy) |

---

## Step 3 · Build the knowledge graph

**Goal:** have the LLM read every chunk of every filing and build the **knowledge graph**: entities, the relationships between them, and summarized communities.

```bash
cd autograph/3_knowledge_graph
source _run.sh            # import (or check), then explore
```

This is the long, expensive step: roughly an hour for the 2025 filings, about 850,000 tokens (the seven 10-Ks alone took 47 minutes in an earlier run). Most of it is LLM calls, so the pace depends on how fast OpenAI answers, and it's the bulk of the OpenAI cost.

### 3.1 What the import does

```python
project.autograph.orchestrate(["sec_filings"])
```

**Orchestration** starts one **importer** job per partition. Each is its own short-lived pod, one per cluster from step 2. For a `FullGraphRAG` partition, the importer:

1. **chunks** each document into ~1,200-token passages with 100 tokens of overlap, and embeds each chunk,
2. has the LLM **extract entities** of the step-2 types from every chunk, each with a name, a type and a description, plus the **relationships** between them,
3. **merges** entities with the same name within the partition,
4. groups closely connected entities into **communities** at several levels, from fine to coarse, and has the LLM write a **report** for each: a title, a summary and findings. Those reports are what GLOBAL search reads in step 4.

A `VectorRAG` partition stops after step 1. AutoGraph tracks which partitions are stale, so running step 3 again when nothing changed returns immediately.

**The import runs on the platform.** Stopping the script doesn't stop it.

> **Gotcha: a "failed" run that succeeded.** Importer jobs retry on transient errors such as an LLM rate limit. We've seen runs end with status `failed` while every job then completed. `main.py` prints a note and carries on, so the counts that follow show what actually got imported.

### 3.2 What got built

Output of the explore part, from an earlier run with the seven 10-Ks only (all the 2025 filings give larger counts):

```text
What got built (collection: documents)
  sec_filings_Documents          7
  sec_filings_Chunks           497
  sec_filings_Entities      15,708
  sec_filings_Communities    1,364
  sec_filings_Relations     83,128

Edge types in the Relations collection (type: from -> to)
  IN_COMMUNITY: sec_filings_Entities -> sec_filings_Communities  x37985
  MENTIONED_IN: sec_filings_Entities -> sec_filings_Chunks  x32665
  RELATED_TO: sec_filings_Entities -> sec_filings_Entities  x10647
  SUB_COMMUNITY_OF: sec_filings_Communities -> sec_filings_Communities  x1334
  PART_OF: sec_filings_Chunks -> sec_filings_Documents  x497

Entities by type (the ontology chosen in step 2)
  financial_metric: 4215      strategic_initiative: 1834   product: 1724
  regulation: 1530            risk_factor: 1408            technology: 1058
  legal_proceeding: 790       location: 730                business_segment: 721
  market: 614                 company: 552                 person: 511

Most connected entities (by RELATED_TO edges)
  ALPHABET INC. (company): 363
  APPLE INC. (company): 320
  TESLA (company): 226
  META PLATFORMS, INC. (company): 202
  MICROSOFT (company): 146
  REVENUE (financial_metric): 146
  NVIDIA CORPORATION (company): 138
  AMAZON.COM, INC. (company): 137

NVIDIA's neighbours (RELATED_TO, either direction)
  COMPETITIVE POSITION -[leads]-> NVIDIA
  SANTA CLARA, CALIFORNIA -[coordinates]-> NVIDIA
  CONSUMER INTERNET COMPANIES -[uses]-> NVIDIA
  RESEARCH AND DEVELOPMENT -[leads]-> NVIDIA
  CHINA -[location]-> NVIDIA
  ...

Top-level community summaries (what GLOBAL search reads)
  Internal Control Over Financial Reporting and Management
  Corporate Board Governance, Dividends, and Buybacks
  Apple Services, R&D, and Business Relationships
  Artificial Intelligence and Generative AI Across Apple, Microsoft, Tesla, Amazon, and NVIDIA
  China-Related NVIDIA Operations and Regulatory Exposure
```

How to read it:

- **From 497 chunks to 15,708 entities.** That's about 32 entities per 1,200-token passage. The entity types are exactly the twelve chosen in step 2: the ontology correction carried through.
- **The seven companies are the hubs.** The most connected entities are the companies themselves, which is what a COMPANY type was for. Under the strategizer's accounting ontology, the hubs would have been line items.
- **Most edges are bookkeeping.** Of 83,128 edges, only 10,647 are `RELATED_TO` (facts between entities). The rest tie the graph together: `MENTIONED_IN` links each entity to the passages it came from (that's what lets an answer point at its source), `IN_COMMUNITY` places entities in communities, and `PART_OF` places chunks in documents.
- **Communities cross company lines.** *"Artificial Intelligence and Generative AI Across Apple, Microsoft, Tesla, Amazon, and NVIDIA"* is a summary no single filing contains. GLOBAL search in step 4 is built on summaries like this.

To see it yourself, open the web UI → database `demo_sec_filing` → **Graphs** → `sec_filings_kg`, or query it with AQL:

```aql
// Who are the people the filings connect to NVIDIA, and how?
FOR n IN sec_filings_Entities FILTER CONTAINS(n.entity_name, "NVIDIA")
  FOR p, r IN 1 ANY n sec_filings_Relations
    FILTER r.type == "RELATED_TO" AND p.entity_type == "person"
    RETURN DISTINCT CONCAT(p.entity_name, " -[", r.relationship_type, "]- ", n.entity_name)
```
```text
JEN-HSUN HUANG -[leads]- NVIDIA CORPORATION
COLETTE M. KRESS -[leads]- NVIDIA CORPORATION
TIMOTHY S. TETER -[leads]- NVIDIA
PLAINTIFFS -[filed]- IN RE NVIDIA CORPORATION SECURITIES LITIGATION
...   (14 rows: the executives, and the parties to NVIDIA's lawsuits)
```

Here is a slice of NVIDIA's neighbourhood, with each neighbour's name and type and the relationship the LLM wrote down:

![Entities around NVIDIA](docs/images/knowledge_graph.png)

It shows what raw LLM extraction looks like: useful links (China, the U.S., cloud service providers, AI solutions, capital expenditures) next to noise ("94,560 Shares", "Usg", "Business"). The caveats below explain where the noise comes from.

| Collection | Kind | What it holds |
|---|---|---|
| `sec_filings_Documents` | node | each 10-K's full text, ready to be chunked |
| `sec_filings_Chunks` | node | ~1,200-token passages, each with an `embedding`: what vector search finds |
| `sec_filings_Entities` | node | `entity_name`, `entity_type`, `description`, `embedding` |
| `sec_filings_Communities` | node | groups of entities at several `level`s, each with an LLM-written `report_json` |
| `sec_filings_Relations` | edge | **every** knowledge-graph edge; its `type` field says which kind |

| `type` | From → To | Read it as |
|---|---|---|
| `PART_OF` | Chunk → Document | "this passage is part of that 10-K" |
| `MENTIONED_IN` | Entity → Chunk | "NVIDIA is mentioned in this passage": the link back to the source text |
| `RELATED_TO` | Entity → Entity | "Colette M. Kress *leads* NVIDIA": the verb is in `relationship_type`, the evidence in `description` |
| `IN_COMMUNITY` | Entity → Community | "NVIDIA belongs to this community" |
| `SUB_COMMUNITY_OF` | Community → Community | the hierarchy, from fine to coarse |

### 3.3 Real-world caveats

- **One company, many names.** The same company can appear as `NVIDIA`, `NVIDIA CORPORATION` and `NVIDIA CORPORATION (NVDA)`. Entities are merged by exact name only. If you need one node per real-world thing, run an entity-resolution pass. ArangoDB is a good place for it, since the duplicates sit next to each other in the graph. For SEC data you even have a natural key: the ticker.
- **"The Company".** Every 10-K calls its filer "the Company", and the LLM faithfully extracts that as an entity of its own.
- **Vague verbs.** Relationship types are often generic (`uses`, `coordinates`). The edge's `description` carries the real meaning.
- **Every build differs.** LLM extraction isn't deterministic, so a rebuild gives different counts. The corpus graph is stable.

---

## Step 4 · Ask questions with the built-in retriever

**Goal:** deploy the **retriever** (AutoRAG) and ask it questions.

```bash
cd autograph/4_base_retriever
source _run.sh            # deploy (or check), then ask three questions (edit QUESTIONS in main.py to ask your own)
```

### 4.1 Deploy the retriever

```python
project.autorag.deploy(chat_model="gpt-5.4-mini", embedding_model="text-embedding-3-small", ...)
```

This starts the second service, the retriever pod, and waits for it to be ready. Recall from [What runs where](#what-runs-where): it holds the question-answering code and its model settings, but **no data**. Every question is answered from ArangoDB. Its `embedding_model` must be the one used in step 2: the question is embedded and compared with chunk vectors, and vectors from different models don't match.

### 4.2 Three ways to search

```python
retriever.ask(question, query_type=QueryType.LOCAL, response_instructions="Answer in at most 150 words.")
```

![The three query modes](docs/images/query_modes.png)

| Mode | Starts from | Best for |
|---|---|---|
| **LOCAL** | the entities named in the question, then their `RELATED_TO` neighbours and the chunks they're `MENTIONED_IN` | a specific fact about a specific thing |
| **GLOBAL** | the community reports | themes and the big picture, across all the filings |
| **UNIFIED** | vector search over chunks, plus graph context around the hits | anything: the default, and the only mode that also works on `VectorRAG` partitions |

Real answers:

**LOCAL**: *Who does NVIDIA name as its competitors?*

> NVIDIA names a broad set of **current competitors**. These include **AMD, Huawei, Intel, Alibaba, Alphabet, Amazon, Baidu, Microsoft, Ambarella, Broadcom, Qualcomm, Renesas Electronics, Samsung, Tesla, Arista Networks, Cisco Systems, Hewlett Packard Enterprise, Lumentum Holdings, and Marvell Technology**.
>
> The context also notes that NVIDIA faces competition from internal teams at some large cloud services companies and system vendors, but those are not named as specific companies.

**GLOBAL**: *What risks do these companies have in common?*

> - **Cybersecurity and data privacy:** cyber incidents, unauthorized access, data breaches, and privacy-law compliance failures may disrupt operations and create liability.
> - **Regulatory and legal scrutiny:** antitrust investigations, litigation, government inquiries, and broader compliance obligations may lead to fines, injunctions, or changes in business practices.
> - **Competition and market pressure:** rivals, pricing pressure, and shifting customer preferences may reduce revenue, margins, and market share.
> - **Operational and supply-chain disruption:** dependence on suppliers, vendors, logistics, and manufacturing partners may affect product delivery and continuity.
> - **Reputational harm:** product failures, security issues, AI governance concerns, and compliance problems may damage trust and brand value.
> - **External and financial pressures:** macroeconomic conditions, geopolitical events, trade restrictions, and market volatility may weaken demand and results.

**UNIFIED**: *How is Microsoft investing in AI?* (abridged)

> Microsoft is investing heavily in **cloud and AI infrastructure** and says these investments will increase operating costs and may affect margins. It is expanding **datacenter locations**, **server capacity**, and the infrastructure needed for growing AI demand, including **computing, storage, network resources, GPUs, land, energy, and networking supplies**. It is also investing in:
> - **AI-enabled products and services** across productivity, cloud, and devices
> - **Microsoft 365 Copilot and agents** to improve productivity
> - **OpenAI integration**, with Azure as the exclusive platform for the OpenAI API

Each mode answers in its own way:

- **LOCAL** starts at the NVIDIA entity and gathers the passages linked to it, so it can list nineteen named competitors.
- **GLOBAL** reads like a synthesis of community reports. No single filing contains "what these seven companies have in common", which is exactly what the community summaries from step 3 are for.
- **UNIFIED** stays close to the text of Microsoft's 10-K.

We asked the LOCAL question three more times, and it named AMD, Intel and Huawei every time. Answers vary in wording and length from run to run.

### 4.3 Where it struggles

Single-company facts work well: asked for Apple's total net sales in fiscal 2025, it answers exactly ($416.161 billion). The weak spot is **the same figure across all seven companies**:

*"Rank all seven companies by revenue in their latest fiscal year."*

> 1. **Apple** — $416.2B (FY2025)
> 2. **Microsoft** — $281.7B (FY2025)
> 3. **Alphabet** — not enough data in the provided context to confirm a total revenue figure
> 4. **NVIDIA** — $130.5B (FY2025)
>
> ... it does not provide the identities or revenue figures for any other three companies. So I cannot reliably rank all seven companies from the supplied context.

The model is honest about the gap, and the figures it gives are right, but it found three of seven. The reason is retrieval, not reasoning. Vector search returns the handful of chunks most similar to the question, and seven income statements written in different words ("net sales", "revenues", "total revenues") don't all make the cut. Pass `include_metadata=True` to `ask()` to see which chunks an answer was built from. [Step 5](#step-5--add-a-custom-retriever-for-exact-figures) fixes this kind of question.

---

## Step 5 · Add a custom retriever for exact figures

**Goal:** answer "how much" questions exactly, for every company, by adding structured data to the graph and a **custom retriever** that searches it.

```bash
cd autograph/5_custom_retriever
source _run.sh            # load (or check) everything, then compare answers
source _run.sh "Which company has the most cash?"   # same, with your own question
```

### 5.1 The problem: text is a poor home for numbers

The knowledge graph is built from text, and text is great for *why* and *how* questions. It's weak at **"how much, for each company"**:

- a figure is one cell in a table inside a 1,200-token chunk, so a search for "revenue" competes with every paragraph that mentions revenue,
- companies use different words for the same thing: Apple and Amazon report "net sales", Alphabet "revenues",
- a top-k search returns the *best-matching* chunks, which may cover three companies and miss four.

We tried making the text search smarter first, ranking each filing's chunks separately so every company is covered. It improved coverage from 4 to 6 of 7 companies on revenue, but stayed unreliable. Numbers belong in structured data.

### 5.2 The fix: structured facts in the same graph

Every number in a 10-K is also published by the SEC as **XBRL** data, with company, concept, period and value. Step 5:

1. **Loads facts.** It reads ten key figures per company (revenue, net income, operating income, R&D, capital expenditures, operating cash flow, cash, total assets, diluted EPS, share repurchases) from SEC's XBRL API, for exactly the fiscal year of the filing in the graph. Each becomes a document in a new `FinancialFacts` collection, with a `text` field written for search, e.g. *"Apple Inc. (AAPL) Revenue for the fiscal year ended 2025-09-27: $416,161 million. Also called: total revenue, net sales, sales, top line."*
2. **Links them into the graph.** It adds a `ReportedIn` edge from each fact to its 10-K in `sec_filings_Documents`, so the structured facts and the extracted text are one connected graph.
3. **Embeds them with the project's model**, via AutoGraph's `POST <autograph>/v1/embed-field-in-collection`, which writes `text_embedding` and creates the vector index.
4. **Registers the custom retriever** as one document in the `Tools` collection.

```text
== 1. Load financial facts from SEC XBRL data and link them to the 10-Ks
   67 facts for 7 companies in `FinancialFacts`, each linked to its 10-K by `ReportedIn`
== 2. Embed the facts (AutoGraph, with the same model as the rest of the graph)
   67 embedded, 0 already were -> field `text_embedding` with a vector index
== 3. Register the custom retriever `financial_facts_v1` in the `Tools` collection
```

Three gaps are real, not bugs. Amazon reports "technology and infrastructure" rather than R&D, and Amazon and Tesla made no buybacks.

### 5.3 What a custom retriever is

**A custom retriever is not a new container.** It's a *recipe*, a document in the `Tools` collection, that the retriever service from step 4 runs when asked. The recipe says what to search, how, and which AQL to run on what it finds:

![How the custom retriever answers](docs/images/custom_retriever.png)

```python
TOOL = {
    "_key": "financial_facts_v1", "tool_id": "financial_facts_v1", "tool_type": "custom_retriever",
    "description": "Exact reported financial figures (revenue, net income, ...) for Apple, Amazon, ...",
    "config": {
        "collection": "FinancialFacts",
        "search_modes": [{"type": "lexical",  "field": "text",           "weight": 0.5},
                         {"type": "semantic", "field": "text_embedding", "weight": 0.5}],
        "top_k": 30, "auto_select_partitions": False,
        "response_instructions": "Use the figures exactly as given. ... When ranking, sort by the numbers ...",
        "aql_config": {"template": "...", "relations_collection": "ReportedIn"},
    },
}
```

The retriever runs it in three stages:

1. **Search.** It finds the `top_k` facts that best match the question, by keywords (BM25 over `text`; the retriever creates the inverted index and view on first use) and by meaning (vector similarity over `text_embedding`), fused by weight.
2. **Your AQL.** It passes those facts to the template as `@nodes`. Ours ranks the companies per metric, because **LLMs are unreliable at sorting numbers and AQL isn't**. It also walks `ReportedIn` to the 10-K each fact came from:
   ```aql
   LET facts = (FOR n IN @nodes LIMIT @top_k RETURN DOCUMENT(n))   // must use @top_k: the service binds it, and AQL rejects unused bind params
   FOR metric IN UNIQUE(facts[*].metric)
     LET ranked = (FOR f IN facts FILTER f.metric == metric SORT f.value DESC RETURN f)
     LET lines = (FOR i IN 0..LENGTH(ranked) - 1   // one numbered line per company: the LLM only copies it
       LET fact = ranked[i]
       LET filing = FIRST(FOR doc IN 1 OUTBOUND fact @@relations_collection RETURN doc)
       RETURN CONCAT(i + 1, ". ", fact.company, ": ", fact.value_text, " (fiscal year ended ", fact.period_end, "; ", filing.file_name, ")"))
     RETURN {metric: metric, ranking_largest_first: lines}
   ```
   It returns one row per metric holding a ready-made numbered list. The search usually finds several metrics at once (revenue, net income, buybacks...), so the model gets each metric's list already in order and only has to copy it.
3. **Answer.** The chat model writes the answer from the rows your AQL returned.

The `description` matters too. In **Deep Search** mode, the retriever's planner reads every tool's description to decide which tools fit a question, so describe what the tool searches and what it's best for.

To call it, a query names the tool: `query_type: 4` (CUSTOM) and `custom_tools: ["financial_facts_v1"]`. The SDK's `ask()` doesn't support that yet, so `main.py` posts to the retriever's REST endpoint, `<retriever>/v1/graphrag-query`.

### 5.4 Base retriever vs custom retriever

Real answers, same questions, same model:

**Rank all seven companies by revenue in their latest fiscal year.**

| Custom retriever (`financial_facts_v1`) | Step-4 retriever (UNIFIED) |
|---|---|
| 1. **Amazon** $716.9B<br>2. **Apple** $416.2B<br>3. **Alphabet** $402.8B<br>4. **Microsoft** $281.7B<br>5. **Meta** $201.0B<br>6. **NVIDIA** $130.5B<br>7. **Tesla** $94.8B | 1. Apple $416.2B<br>2. Microsoft $281.7B<br>3. Alphabet: *not enough data*<br>4. NVIDIA $130.5B<br>*"... I cannot reliably rank all seven companies"* |

**Which company spent the most on capital expenditures, and how much did each of them spend?**

| Custom retriever | Step-4 retriever |
|---|---|
| **Amazon**, at $131,819 million.<br>AMZN $131,819M · GOOGL $91,447M · META $69,691M · MSFT $64,551M · AAPL $12,715M · TSLA $8,527M · NVDA $3,236M | **Alphabet**, at $91.4 billion *(wrong: Amazon spent more)*.<br>Meta $72.22B; Tesla *"more than $20 billion expected in 2026"*; Apple: *no figure in the context* |

The custom retriever answers both questions completely and correctly, for every company. The step-4 retriever finds a few figures and, on the second question, names the wrong leader, because it never saw Amazon's cash-flow statement.

To ask your own side by side, pass it on the command line: `source _run.sh "Which company has the most cash?"`, or add it to `QUESTIONS` in `5_custom_retriever/main.py`.

The custom retriever doesn't make the model smarter. It hands the model **the right rows, already ranked**. That's the general pattern: when a question needs precise data, put the data in ArangoDB next to the graph and give the retriever an AQL recipe for it.

### 5.5 Three things we learned building it

- **Custom data needs a `partition_id`.** The retriever routes each question to the relevant partitions and **filters every search hit by `partition_id`**. Our first facts had none, and the tool silently returned nothing: `failed_tools` was empty, but so was the context. Each fact now carries the `partition_id` of the filing it's linked to. But the retriever also routes each question to the three partitions it thinks fit best, and those often aren't the ones the facts are in, so the tool sets `auto_select_partitions: false` in its own `config` to search every partition. Being in the tool, it applies wherever the tool runs, including Deep Search in the web UI. Step 5's request sends it too. Pass `include_metadata: true` to see the routing (`partition_routing`) and what was retrieved.
- **If your AQL fails, you don't get an error.** The retriever falls back to the raw search hits (whole documents, embeddings included, in search-score order), and the answer just looks a little off. Ours failed because the service binds `@top_k` to every template and AQL rejects a bind parameter the query doesn't use (`ERR 1552`). The template now uses `@top_k`, with a default in `bind_params`. To check what the model gets, ask the tool to quote a field only your AQL produces, such as `ranking_largest_first`.
- **The recipe is data.** To change the retriever, edit `TOOL` in `main.py` and run step 5 again. It overwrites the document, and the next question uses the new version, with no redeploy.

---

## Step 6 · Tear it all down

**Goal:** remove everything the demo created, so no service keeps running and nothing is left behind.

```bash
cd autograph/6_teardown
source _run.sh            # shows what exists, then asks before each deletion
source _run.sh --remove_all   # no questions: delete everything, including a local platform
```

```text
On https://<your-deployment>:8529: database `demo_sec_filing` exists, 82 uploaded files, secret profile `openai_demo` exists
Delete all graphs / data from the arango-platform? [Y/n] y
Delete the whole local platform (kind cluster `arango-platform`)? [y/N] n
- undeployed the services
- deleted project `sec_filings`
- deleted 82 uploaded files in ['sec_filings', 'sec_filings']
- dropped database `demo_sec_filing`
- deleted secret profile `openai_demo`
Data clean. To build it all again, start over at step 2.
```

The demo created things in five places, removed here in reverse order of creation:

| # | What | Where it lives | Why this order |
|---|---|---|---|
| 1 | the retriever and AutoGraph **services** | pods in the cluster | they use the data, and cost resources while running |
| 2 | the **project** record | control plane | it points at the services and files |
| 3 | the uploaded **files** | File Manager | see the trap below |
| 4 | the **database** | ArangoDB | takes every collection with it: both graphs, `FinancialFacts`, `Tools`, the query log |
| 5 | the **secret profile** | control plane, shared by all databases | last, because the services needed it until they stopped |

> **The trap: files live outside the database.** Dropping the database does **not** delete uploaded files. Worse, AutoGraph *locks* every file that's part of a built corpus (`safe_to_delete: false`), and a plain delete skips locked files without failing. We hit this while writing the demo: a rebuild showed 9 documents instead of 7, two of them reports that should have been deleted, because a new project with the same name and category picked them up. The teardown therefore unlocks the scope first (`POST .../rag-input/safe-to-delete-scope`), then deletes it, and reports what was deleted or is still locked.

The SDK can't yet delete projects, files or secret profiles, so those use the platform's REST API through the SDK's connection. The teardown doesn't touch anything else on the deployment, or your local files: rebuild from step 2 without downloading again. If you installed the local platform in step 0, a second question offers to delete all of it too (the kind cluster `arango-platform`, default no) and stops the port-forward.

---

## Glossary

| Term | Meaning |
|---|---|
| **Project** | The AI Suite's container for one knowledge base: files, services and collections. Its collections are named `<project>_...`. |
| **Category** | A label grouping uploaded files inside a project (`sec_filings`). AutoGraph builds and imports by category. |
| **Scope** | The File Manager's path of labels for a file: `[project, category]`. |
| **Secret profile** | An API key stored encrypted by the control plane, referred to by ID. |
| **Cluster** / **domain** | A group of similar documents in the corpus graph. |
| **Strategy** / **partition** | The plan for one cluster: `FullGraphRAG` or `VectorRAG`, plus the entity types to extract. Each cluster is imported as one partition. |
| **Chunk** | A ~1,200-token slice of a document, with its embedding. What vector search finds. |
| **Entity** | A thing the LLM found in the text: a name, a type, a description. |
| **Community** | A group of closely related entities, with an LLM-written report. What GLOBAL search reads. |
| **Retriever** (AutoRAG) | The service that turns a question into an answer using the graph. Holds code and settings, no data. |
| **Custom retriever** / **tool** | A search recipe in the `Tools` collection: what to search, how, and which AQL to run on the results. Run by the retriever. |

## What it costs

LLM calls are paid to OpenAI with your key. **Step 3 is by far the largest**: the LLM reads every chunk (about 850,000 tokens of filings) and then writes a report for every community. Steps 2, 4 and 5 make a handful of calls each. The demo uses `gpt-5.4-mini` and `text-embedding-3-small` to keep it cheap. Change `CHAT_MODEL` and `EMBEDDING_MODEL` in `setup.py`; every step reads them from there. **The embedding model must be the same in every step**, which keeping it in one place guarantees.

The services also use cluster resources until you remove them in [step 6](#step-6--tear-it-all-down).

## Files

```text
autograph/
├── README.md               this guide
├── .gitignore
├── requirements.txt        the Python packages for every step (installed into venv/)
├── setup.py                settings shared by every step's main.py (import setup as my)
├── venv/                   the Python environment shared by every step (created by the first _run.sh)
├── docs/                   images and diagrams for this guide (Mermaid sources in docs/diagrams/)
├── data/                   generated by step 1, no code: sec-edgar-filings/ (raw) and sec_markdown/
├── 0_optional_docker/      main.py · _run.sh · README.md
├── 1_example_data/         main.py · _run.sh · README.md
├── 2_corpus_graph/         main.py · _run.sh · README.md
├── 3_knowledge_graph/      ...
├── 4_base_retriever/
├── 5_custom_retriever/
└── 6_teardown/
```

Each step folder also has its own short `README.md` for when you're working inside that folder. This guide is the complete version.

To re-render a diagram after editing its source:
`npx -y @mermaid-js/mermaid-cli -i docs/diagrams/architecture.mmd -o docs/images/architecture.png -c docs/diagrams/mermaid-config.json -b white -s 2 -w 1400`

## Learn more

- AutoGraph: https://docs.arango.ai/agentic-ai-suite/autograph/
- Retriever search modes: https://docs.arango.ai/contextual-data-platform/autorag/executing-queries/
- Custom retrievers: https://docs.arango.ai/contextual-data-platform/autorag/search-methods/custom-retriever/
- Deep Search: https://docs.arango.ai/agentic-ai-suite/autorag/search-methods/deep-search/
- Local install: https://docs.arango.ai/get-started/
- Python SDK: https://github.com/arangoml/arango-ai-sdk

*Data: Form 10-K annual reports and XBRL financial data filed with the U.S. Securities and Exchange Commission, public, via [SEC EDGAR](https://www.sec.gov/edgar/search/).*
