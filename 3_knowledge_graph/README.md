# Step 3: build the knowledge graph

**Goal:** have the LLM read every chunk of every filing and build the **knowledge graph**: entities, the relationships between them, and summarized communities.

```bash
cd demos/autograph/3_knowledge_graph
source _run.sh            # import (or check), then explore
source _run.sh explore    # only explore
```

**This is the long, expensive step:** 30–50 minutes for the seven 10-Ks (47 in our run), and most of the demo's OpenAI cost. Progress prints whenever the phase changes.

## What `main.py` does, in order

### 1. Build the knowledge graph

```python
project = connect_ai().project.get(project_name="SEC10K_py")            # ln:31
project.autograph.orchestrate(["annual_reports"], poll_interval=15, ...)  # ln:33
```

`orchestrate()` starts one **importer** pod per partition (here, one). The importer:

1. cuts each document into ~1,200-token **chunks** (100 tokens of overlap) and embeds them,
2. has the LLM extract **entities** of the step-2 types, plus the **relationships** between them, from every chunk,
3. merges entities with the same name,
4. groups entities into **communities** at several levels and has the LLM write a report for each. GLOBAL search reads these reports in step 4.

**It runs on the platform, not on your laptop.** Stopping the script doesn't stop the import. Running the step again after it finished returns at once, because AutoGraph skips partitions that are up to date.

```python
except IngestionFailedError as e:                                       # ln:35
```

Importer jobs retry on transient errors such as an LLM rate limit, so a run can end `failed` while every partition imported. The step prints a note and carries on: the counts below show what actually got built.

### 2. Explore it with AQL

Everything the import built is ordinary ArangoDB collections:

```python
db.collection("SEC10K_py_Entities").count()                             # ln:44  documents per collection
show("Edge types in the Relations collection", "FOR e IN SEC10K_py_Relations COLLECT type = e.type ...")  # ln:46
show("Entities by type", "FOR e IN SEC10K_py_Entities COLLECT type = e.entity_type ...")                  # ln:53
show("Most connected entities", "FOR r IN SEC10K_py_Relations FILTER r.type == 'RELATED_TO' ...")         # ln:59
show("NVIDIA's neighbours", "FOR n IN SEC10K_py_Entities ... FOR other, r IN 1 ANY n SEC10K_py_Relations ...")  # ln:67
show("Top-level community summaries", "FOR c IN SEC10K_py_Communities SORT c.level DESC ...")           # ln:75
```

The NVIDIA query is a **graph traversal**: `1 ANY n` walks one hop along `RELATED_TO` edges, in either direction. The community summaries are what GLOBAL search reads in step 4.

## What you get

```text
SEC10K_py_Documents          7
SEC10K_py_Chunks           497
SEC10K_py_Entities      15,708
SEC10K_py_Communities    1,364
SEC10K_py_Relations     83,128     (10,647 of them RELATED_TO between entities)
```

The seven companies are the most connected entities, and the top community summaries cross company lines, e.g. *"Artificial Intelligence and Generative AI Across Apple, Microsoft, Tesla, Amazon, and NVIDIA"*.

To browse it, open the web UI → database `sec_filings_py` → **Graphs** → `SEC10K_py_kg`.

**The full explanation** (every collection and edge type, how to read the output, an AQL example, and the real-world caveats) is in the guide: [Step 3 · Build the knowledge graph](../README.md#step-3--build-the-knowledge-graph).

**Next:** [step 4](../4_base_retriever/) deploys a retriever and asks questions.
