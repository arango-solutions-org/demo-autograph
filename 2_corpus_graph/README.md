# Step 2: build the corpus graph, then review it

**Goal:** get the seven 10-Ks onto the platform and let AutoGraph build the **corpus graph**: a map of the documents that says which ones are alike and how each group should be turned into a knowledge graph. Then review that plan and **correct it** before step 3 spends money on it.

```bash
cd demos/autograph/2_corpus_graph
source _run.sh            # build (or check) everything, then print the review
```

Takes about a minute (more if the platform has to download the AutoGraph image first). It costs one embedding per document and one LLM call per cluster.

## What `main.py` does, in order

### 1. Connect, and create the database

```python
client = ArangoClient(hosts=my.ARANGO_URL, verify_override=my.VERIFY_TLS)                    # ln:22
sys_db = client.db("_system", username=my.ARANGO_USERNAME, password=my.ARANGO_PASSWORD)                 # ln:23
sys_db.create_database("demo_sec_filing")                                              # ln:24
db = client.db(my.ARANGO_DB_NAME, username=my.ARANGO_USERNAME, password=my.ARANGO_PASSWORD)                    # ln:25
ai = ArangoAIClient(my.ARANGO_URL, my.ARANGO_USERNAME, my.ARANGO_PASSWORD, my.ARANGO_DB_NAME, verify=my.VERIFY_TLS)   # ln:26
```

That's all it takes to connect: `ArangoClient` (python-arango) for the database and AQL, `ArangoAIClient` (the AI Suite SDK) for projects and services. The `my.` settings come from `setup.py`, which reads them from `.env`.

A **database** is ArangoDB's unit of isolation: collections, graphs, users' permissions and AI Suite projects all live inside one. Only the `_system` database can create others. Everything this demo builds goes into `demo_sec_filing`, so step 6 can remove it all in one go.

### 2. Create the AI Suite project

```python
ai.project.create(project_name="sec_filings", project_type="autograph", ...)  # ln:36
```

A **project** is the AI Suite's container for one knowledge base: its uploaded files, its services, and the collections they write. Every collection it creates is named `sec_filings_...`, so several projects can share one database. `ai` is the SDK client (`ArangoAIClient`): it signs in with your user and password, keeps a token, and is bound to our database.

### 3. Store the OpenAI key as a secret profile

```python
ai.secret_profile.create(name="openai_demo", secret=my.OPENAI_API_KEY, provider="openai")  # ln:49
```

AutoGraph and the retriever call OpenAI **from inside the platform**, not from your laptop. Rather than hand them your key, you send it once to the control plane. It stores the key encrypted and gives back a **profile ID**, and from then on the services are told "use profile X". The key never travels again, and you can rotate it in one place.

### 4. Upload the filings

```python
ai.files.upload_files(files[i:i + 100], scope=["sec_filings", "sec_filings"])  # ln:59  in batches of 100 files
```

Files go to the platform's **File Manager**, under a **scope**: a path of labels, here `[project, category]`. The **category** (`sec_filings`) is how AutoGraph finds them later ("build category `sec_filings`"). A project can have several categories, for example contracts next to tickets, and each becomes its own corpus *module*.

One request carries at most 100 files, so the step uploads in batches. Uploading a name that already exists would store a *new version* of that file; after a teardown, every name is new.

### 5. Deploy the AutoGraph service

```python
project.autograph.deploy(chat_model="gpt-5.4-mini", embedding_model="text-embedding-3-small",  # ln:67
                         chat_secret_profile_id=..., embedding_secret_profile_id=..., ...)
```

AutoGraph is not a library on your laptop. It's a **service**: the control plane starts a container (a Kubernetes pod) for this project, and the step waits for its health check. What lives in it is the graph-building code and the project's model settings. What doesn't is the data: it reads files from the File Manager and writes everything to ArangoDB. See [What runs where](../README.md#what-runs-where).

**The embedding model chosen here is used everywhere afterwards.** It turns documents, chunks and later your questions into vectors, and vectors from different models can't be compared. Step 4's retriever must use the same one.

### 6. Build the corpus graph

```python
project.autograph.corpus_build(["sec_filings"], incremental=db.has_collection("sec_filings_sources"))  # ln:83
```

AutoGraph:
1. embeds each document as a whole: one 512-dimension vector per file (`text-embedding-3-small`, shortened by the platform),
2. finds each document's most similar documents with a **hybrid** search that combines vector similarity (*semantic*) with keyword matching (*lexical*, BM25), and links them with `SIMILAR_TO` edges,
3. runs community detection on those edges to group the documents into **clusters**.

`incremental` is `True` when a corpus graph already exists (its `sec_filings_sources` collection is there): AutoGraph then keeps what's built and adds or updates the category's files. On the first run, after a teardown, it's `False`: a fresh build.

### 7. Choose a strategy per cluster, then correct it

```python
project.autograph.strategize(["sec_filings"])  # ln:98
```

The **strategizer** has an LLM read each cluster and write a **strategy** for it (one document in `sec_filings_rags`):

- `FullGraphRAG` (extract a full knowledge graph: entities, relationships, communities) or `VectorRAG` (cut into chunks and embed only: cheaper, no graph),
- the **entity types** worth extracting: the *ontology*.

**This is where you step in.** Here is what the strategizer proposed in three runs on the same seven 10-Ks:

| run | proposed entity types |
|---|---|
| 1 | FINANCIAL_STATEMENT, ACCOUNTING_POLICY, FINANCIAL_ASSET, INVENTORY, VARIABLE_INTEREST_ENTITY, AUDIT_OPINION, ... |
| 2 | TAX_RATE, TAX_CREDIT, TAX_ASSET, VALUATION_ALLOWANCE, CASH_AND_CASH_EQUIVALENTS, OPERATING_CASH_FLOW, ... |
| 3 | ADVERTISING_METRIC, ADVERTISING_REVENUE, SUBSCRIPTION_SERVICE, CLOUD_SERVICE, DEVICE_PRODUCT, ... |

Each is a reasonable reading of *some* part of a 10-K, because the strategizer samples the text and a 10-K is half financial statements. None includes COMPANY or PERSON, and none is stable. A graph built on run 1's types could not answer "who does NVIDIA compete with?".

The strategy is only a **proposal**: a document in the database, written before any extraction money is spent. Entity types (aka ontology) can be supplied in `main.py`, or if left `None`, AutoGraph will automatically discover and build an ontology:

```python
ENTITY_TYPES = None  # or ["COMPANY", "PERSON", "PRODUCT", ...] to replace the strategizer's proposed ontology   # ln:14
```

The SDK has no call for this yet, so `main.py` uses AutoGraph's REST endpoint through the SDK's signed-in connection. It answers `409` while an import is running.

```python
for s in project.autograph.strategies().strategies:                    # ln:102
    if ENTITY_TYPES and s.strategy_type == "FullGraphRAG":             # ln:103
        ai.communication.send_request("patch", ".../v1/rag-strategizer/strategy/<cluster_id>",   # ln:104
                                      data={"strategy_type": ..., "entity_types": ENTITY_TYPES})
```

### 8. Review

```python
db.aql.execute("FOR s IN sec_filings_sources FOR d IN 1 OUTBOUND s sec_filings_corpus_relations ...")  # ln:113  file -> cluster
db.aql.execute("FOR e IN sec_filings_similarities SORT e.rrf_score DESC LIMIT 5 ...")              # ln:121  most similar pairs
db.aql.execute("FOR r IN sec_filings_rags ...")                                                     # ln:128  strategy per cluster
```

All of the above is ordinary ArangoDB data, so the review is a few AQL queries. The output looks like this (file names, clusters and counts depend on your run):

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

How to read it:

- **Several clusters.** Similar documents land together: the seven 10-Ks follow the same SEC template, the earnings-release 8-Ks look alike, and the two-row Form 4 trade tables look nothing like either. Each cluster gets its own strategy. (With the seven 10-Ks alone, AutoGraph found a single cluster.)
- **The strategies differ.** Expect `FullGraphRAG` for clusters of long, rich documents such as the 10-Ks, and possibly `VectorRAG` for short, uniform ones such as the Form 4s.
- **`=u` in IDs** is an escaped underscore: partition IDs use `_` as a separator, so `sec_filings` becomes `sec=ufilings`. `sec=ufilings_sec=ufilings_0_a` reads "project `sec_filings`, category `sec_filings`, cluster 0".

![The corpus graph](../docs/images/corpus_graph.png)

To see it yourself, open the web UI → database `demo_sec_filing` → **Graphs** → `sec_filings_CorpusGraph`.

## What got built

| Collection | Kind | One per... |
|---|---|---|
| `sec_filings_sources` | node | uploaded file: its text, filename and embedding |
| `sec_filings_domains` | node | cluster, with its `members` |
| `sec_filings_modules` | node | category (`sec_filings`) |
| `sec_filings_rags` | node | cluster: the strategy (`strategy_type`, `entity_types`, chunk size, import status) |
| `sec_filings_similarities` | edge | similar pair: `SIMILAR_TO`, with `semantic_rank`, `lexical_rank` and the fused `rrf_score` |
| `sec_filings_corpus_relations` | edge | membership: `IN_DOMAIN` (file → cluster), `HAS_CLUSTER` (module → cluster), `INGESTED_AS` (cluster → strategy) |

## Try it

- **Change the ontology.** Set `ENTITY_TYPES` to your own list (it's `None` now, which keeps the strategizer's proposal), run step 6's teardown, then steps 1 to 3 again, and compare the graph you get.
- **More documents.** Add years or forms in step 1 (`YEARS`, `FORMS`), tear down, and run steps 1 to 3 again. Uploads go in batches of 100 files, the most one request carries.

**Next:** [step 3](../3_knowledge_graph/) has the LLM read every chunk and build the knowledge graph.
