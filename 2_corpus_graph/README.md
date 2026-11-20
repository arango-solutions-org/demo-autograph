# Step 2: build the corpus graph, then review it

**Goal:** get the seven 10-Ks onto the platform and let AutoGraph build the **corpus graph**: a map of the documents that says which ones are alike and how each group should be turned into a knowledge graph. Then review that plan and **correct it** before step 3 spends money on it.

```bash
cd demos/autograph/2_corpus_graph
source _run.sh            # build (or check) everything, then print the review
source _run.sh review     # only print the review
```

Takes about a minute (more if the platform has to download the AutoGraph image first). It costs one embedding per document and one LLM call per cluster.

## What `main.py` does, in order

### 1. Create the database

```python
sys_db.create_database("sec_filings_py")  # ln:56
```

A **database** is ArangoDB's unit of isolation: collections, graphs, users' permissions and AI Suite projects all live inside one. Only the `_system` database can create others. Everything this demo builds goes into `sec_filings_py`, so step 6 can remove it all in one go.

### 2. Create the AI Suite project

```python
ai.project.create(project_name="SEC10K_py", project_type="autograph", ...)  # ln:66
```

A **project** is the AI Suite's container for one knowledge base: its uploaded files, its services, and the collections they write. Every collection it creates is named `SEC10K_py_...`, so several projects can share one database. `ai` is the SDK client (`ArangoAIClient`): it signs in with your user and password, keeps a token, and is bound to our database.

### 3. Store the OpenAI key as a secret profile

```python
ai.secret_profile.create(name="SEC10K_py-openai", secret=os.environ["OPENAI_API_KEY"], provider="openai")  # ln:76
```

AutoGraph and the retriever call OpenAI **from inside the platform**, not from your laptop. Rather than hand them your key, you send it once to the control plane. It stores the key encrypted and gives back a **profile ID**, and from then on the services are told "use profile X". The key never travels again, and you can rotate it in one place.

### 4. Upload the filings

```python
ai.files.upload_files(files, scope=["SEC10K_py", "annual_reports"])  # ln:85
```

Files go to the platform's **File Manager**, under a **scope**: a path of labels, here `[project, category]`. The **category** (`annual_reports`) is how AutoGraph finds them later ("build category `annual_reports`"). A project can have several categories, for example contracts next to tickets, and each becomes its own corpus *module*.

Uploading a name that already exists stores a *new version* of that file, so the step uploads only the names the project doesn't list yet.

### 5. Deploy the AutoGraph service

```python
project.autograph.deploy(chat_model="gpt-5.4-mini", embedding_model="text-embedding-3-small",  # ln:92
                         chat_secret_profile_id=..., embedding_secret_profile_id=..., ...)
```

AutoGraph is not a library on your laptop. It's a **service**: the control plane starts a container (a Kubernetes pod) for this project, and the step waits for its health check. What lives in it is the graph-building code and the project's model settings. What doesn't is the data: it reads files from the File Manager and writes everything to ArangoDB. See [What runs where](../README.md#what-runs-where).

**The embedding model chosen here is used everywhere afterwards.** It turns documents, chunks and later your questions into vectors, and vectors from different models can't be compared. Step 4's retriever must use the same one.

### 6. Build the corpus graph

```python
project.autograph.corpus_build(["annual_reports"], incremental=False)  # ln:104
```

AutoGraph:
1. embeds each document as a whole: one 512-dimension vector per file (`text-embedding-3-small`, shortened by the platform),
2. finds each document's most similar documents with a **hybrid** search that combines vector similarity (*semantic*) with keyword matching (*lexical*, BM25), and links them with `SIMILAR_TO` edges,
3. runs community detection on those edges to group the documents into **clusters**.

`incremental=True` is used when the corpus already exists: it adds new files without rebuilding.

### 7. Choose a strategy per cluster, then correct it

```python
project.autograph.strategize(["annual_reports"])  # ln:114
```

The **strategizer** has an LLM read each cluster and write a **strategy** for it (one document in `SEC10K_py_rags`):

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
ENTITY_TYPES = None  # or ["COMPANY", "PERSON", "PRODUCT", ...] to replace the strategizer's proposed ontology   # ln:15
```

The SDK has no call for this yet, so `main.py` uses AutoGraph's REST endpoint through the SDK's signed-in connection. It answers `409` while an import is running.

```python
for s in project.autograph.strategies().strategies:                    # ln:117
    if ENTITY_TYPES and s.strategy_type == "FullGraphRAG":             # ln:118
        ai.communication.send_request("patch", ".../v1/rag-strategizer/strategy/<cluster_id>",   # ln:120
                                      data={"strategy_type": ..., "entity_types": ENTITY_TYPES})
```

### 8. Review

```python
review(db)                                                             # ln:124 (defined at ln:19)
db.aql.execute("FOR s IN SEC10K_py_sources FOR d IN 1 OUTBOUND s SEC10K_py_corpus_relations ...")  # ln:23  file -> cluster
db.aql.execute("FOR e IN SEC10K_py_similarities SORT e.rrf_score DESC LIMIT 5 ...")              # ln:31  most similar pairs
db.aql.execute("FOR r IN SEC10K_py_rags ...")                                                     # ln:38  strategy per cluster
```

All of the above is ordinary ArangoDB data, so the review is a few AQL queries. Real output:

```text
Documents (sources) and their cluster (domain):
  AAPL_FY2025_10-K.md  ->  cluster_SEC10K=upy_annual=ureports_0  (512-dim embedding)
  AMZN_FY2025_10-K.md  ->  cluster_SEC10K=upy_annual=ureports_0  (512-dim embedding)
  ...                       (all seven in the same cluster)

Most similar pairs (SIMILAR_TO, by fused rank score):
  NVDA_FY2025_10-K.md ~ TSLA_FY2025_10-K.md  semantic rank 1, lexical rank 1
  AAPL_FY2025_10-K.md ~ GOOGL_FY2025_10-K.md  semantic rank 1, lexical rank 1
  MSFT_FY2025_10-K.md ~ AMZN_FY2025_10-K.md  semantic rank 1, lexical rank 2
  ...

Strategy per cluster (rags):
  SEC10K=upy_annual=ureports_0_a: FullGraphRAG, 7 docs
    entity types: COMPANY, PERSON, PRODUCT, TECHNOLOGY, BUSINESS_SEGMENT, MARKET, RISK_FACTOR, ...
```

How to read it:

- **One cluster.** Every 10-K follows the same SEC template, so to an embedding model they're all one kind of document. That's a correct result: in a mixed corpus (10-Ks next to earnings-call transcripts and press releases) you would see one cluster per kind.
- **The pairs make sense.** Microsoft is closest to Amazon (cloud), and Apple to Alphabet (devices, app stores, services).
- **`=u` in IDs** is an escaped underscore: partition IDs use `_` as a separator, so `SEC10K_py` becomes `SEC10K=upy`. `SEC10K=upy_annual=ureports_0_a` reads "SEC10K_py, annual_reports, cluster 0".

![The corpus graph](../docs/images/corpus_graph.png)

To see it yourself, open the web UI → database `sec_filings_py` → **Graphs** → `SEC10K_py_CorpusGraph`.

## What got built

| Collection | Kind | One per... |
|---|---|---|
| `SEC10K_py_sources` | node | uploaded file: its text, filename and embedding |
| `SEC10K_py_domains` | node | cluster, with its `members` |
| `SEC10K_py_modules` | node | category (`annual_reports`) |
| `SEC10K_py_rags` | node | cluster: the strategy (`strategy_type`, `entity_types`, chunk size, import status) |
| `SEC10K_py_similarities` | edge | similar pair: `SIMILAR_TO`, with `semantic_rank`, `lexical_rank` and the fused `rrf_score` |
| `SEC10K_py_corpus_relations` | edge | membership: `IN_DOMAIN` (file → cluster), `HAS_CLUSTER` (module → cluster), `INGESTED_AS` (cluster → strategy) |

## Try it

- **Change the ontology.** Edit `ENTITY_TYPES`, then run `source _run.sh` again *before* step 3. Set it to `None` to keep the strategizer's proposal and compare the graph you get.
- **Add documents later.** Put more files in `../data/sec_markdown/` and run this step again: it uploads only the new ones and adds them with `incremental=True`.

**Next:** [step 3](../3_knowledge_graph/) has the LLM read every chunk and build the knowledge graph.
