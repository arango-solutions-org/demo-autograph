# Step 3: build the knowledge graph

**Goal:** have the LLM read every chunk of every filing and build the **knowledge graph**: entities, the relationships between them, and summarized communities.

```bash
cd demos/autograph/3_knowledge_graph
source _run.sh            # import (or check), then explore
```

**This is the long, expensive step:** roughly an hour for the 2025 filings, about 850,000 tokens (the seven 10-Ks alone took 47 minutes in an earlier run), and most of the demo's OpenAI cost. Progress prints whenever the phase changes.

## What `main.py` does, in order

### 1. Build the knowledge graph

```python
ai = ArangoAIClient(my.ARANGO_URL, my.ARANGO_USERNAME, my.ARANGO_PASSWORD, my.ARANGO_DB_NAME, verify=my.VERIFY_TLS)  # ln:18
project = ai.project.get(project_name="sec_filings")                       # ln:19
project.autograph.orchestrate(["sec_filings"], poll_interval=15, ...)  # ln:34
```

`orchestrate()` starts one **importer** pod per partition (here, one). The importer:

1. cuts each document into ~1,200-token **chunks** (100 tokens of overlap) and embeds them,
2. has the LLM extract **entities** of the step-2 types, plus the **relationships** between them, from every chunk,
3. merges entities with the same name,
4. groups entities into **communities** at several levels and has the LLM write a report for each. GLOBAL search reads these reports in step 4.

**It runs on the platform, not on your laptop.** Stopping the script doesn't stop the import. Running the step again after it finished returns at once, because AutoGraph skips partitions that are up to date.

```python
except IngestionFailedError as e:                                       # ln:36
```

Importer jobs retry on transient errors such as an LLM rate limit, so a run can end `failed` while every partition imported. The step prints a note and carries on: the counts below show what actually got built.

### 2. Explore it with AQL

Everything the import built is ordinary ArangoDB collections:

```python
db.collection("sec_filings_Entities").count()                             # ln:46  documents per collection
show("Edge types in the Relations collection", "FOR e IN sec_filings_Relations COLLECT type = e.type ...")  # ln:49
show("Entities by type", "FOR e IN sec_filings_Entities COLLECT type = e.entity_type ...")                  # ln:56
show("Most connected entities", "FOR r IN sec_filings_Relations FILTER r.type == 'RELATED_TO' ...")         # ln:62
show("NVIDIA's neighbours", "FOR n IN sec_filings_Entities ... FOR other, r IN 1 ANY n sec_filings_Relations ...")  # ln:70
show("Top-level community summaries", "FOR c IN sec_filings_Communities SORT c.level DESC ...")           # ln:78
```

The NVIDIA query is a **graph traversal**: `1 ANY n` walks one hop along `RELATED_TO` edges, in either direction. The community summaries are what GLOBAL search reads in step 4.

## What you get

```text
sec_filings_Documents          7
sec_filings_Chunks           497
sec_filings_Entities      15,708
sec_filings_Communities    1,364
sec_filings_Relations     83,128     (10,647 of them RELATED_TO between entities)
```

The seven companies are the most connected entities, and the top community summaries cross company lines, e.g. *"Artificial Intelligence and Generative AI Across Apple, Microsoft, Tesla, Amazon, and NVIDIA"*.

To browse it, open the web UI → database `demo_sec_filing` → **Graphs** → `sec_filings_kg`.

**The full explanation** (every collection and edge type, how to read the output, an AQL example, and the real-world caveats) is in the guide: [Step 3 · Build the knowledge graph](../README.md#step-3--build-the-knowledge-graph).

**Next:** [step 4](../4_base_retriever/) deploys a retriever and asks questions.
