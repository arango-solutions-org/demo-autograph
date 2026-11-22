# Step 5: add a custom retriever for exact figures

**Goal:** answer "how much" questions exactly, for every company, by adding structured financial data to the graph and a **custom retriever** that searches it.

```bash
cd demos/autograph/5_custom_retriever
source _run.sh            # load (or check) everything, then compare answers
source _run.sh "Which company has the most cash?"   # same, with your own question
```

## What `main.py` does, in order

### 0. Find the retriever

The custom retriever runs inside the step-4 retriever service. If step 4 hasn't deployed one, step 5 deploys it (ln:98).

### 1. Load the facts and link them into the graph

```python
METRICS = {"Revenue": (["Revenues", "RevenueFromContractWithCustomer...", ...], "total revenue, net sales, ..."), ...}  # ln:26
for doc in db.aql.execute("FOR d IN sec_filings_Documents ... FILTER CONTAINS(name, '_10-K_') OR ..."):  # ln:118  the 10-Ks
for ticker, (company, end, doc) in sorted(tenks.items()):                        # ln:131
    sec_facts = json.load(urllib.request.urlopen(request))["facts"]["us-gaap"]   # ln:134  SEC XBRL API
    found = annual_value(sec_facts, tags, end)                                   # ln:137  the figure for that fiscal year
db.collection("FinancialFacts").insert_many(facts, overwrite_mode="update", raise_on_document_error=True)  # ln:148
db.collection("ReportedIn").insert_many(edges, overwrite_mode="update", raise_on_document_error=True)      # ln:149  fact -> its 10-K
```

Ten key figures per company (revenue, net income, capex, R&D, cash, ...) from SEC's XBRL API, for the fiscal year of each 10-K in the graph: 67 facts in all. Companies tag the same idea differently (Apple "net sales", Alphabet "revenues"), so `METRICS` lists the tags to try plus everyday synonyms. Each fact gets a `ReportedIn` edge to its 10-K in `sec_filings_Documents`. Step 5 finds each 10-K by its file name (`AAPL_10-K_2025-09-27_….md`) or its title line, and names any company whose 10-K it can't find in the graph. Like step 1, this needs `MY_EMAIL` in `.env`: the SEC (not Arango) asks every caller for a contact email.

### 2. Embed them with the project's model

```python
ai.communication.send_request("post", ".../v1/embed-field-in-collection",      # ln:155
                              data={"collection": "FinancialFacts", "field": "text"})
```

AutoGraph embeds each fact's `text` with the same model as the rest of the graph, and adds a vector index.

### 3. Register the custom retriever

```python
TOOL = {"_key": "financial_facts_v1", "tool_type": "custom_retriever", "description": ..., "config": {...}}  # ln:44
db.collection("Tools").insert(TOOL, overwrite=True)                             # ln:164
```

### 4. Ask, and compare with step 4

```python
ai.communication.send_request("post", ".../v1/graphrag-query",                  # ln:172
    data={"query": question, "query_type": 4, "custom_tools": ["financial_facts_v1"], "auto_select_partitions": False, ...})  # ln:173
retriever.ask(question, query_type=QueryType.UNIFIED, ...)                      # ln:178  the step-4 way
```

The SDK's `ask()` doesn't support custom queries yet, so `main.py` calls the retriever's REST endpoint. It asks each question in `QUESTIONS` (ln:76) both ways, side by side (ln:168). Add your own there, or pass one on the command line: `source _run.sh "Which company has the most cash?"`.

## What a custom retriever is

**Not a new container.** It's a recipe, stored as a document, that the retriever from step 4 runs. The recipe has three parts:

```python
"description": "Exact reported financial figures ... Best for questions asking how much ...",   # ln:46
"collection": "FinancialFacts",                                                  # ln:52
"search_modes": [{"type": "lexical", ...}, {"type": "semantic", ...}],          # ln:53
"template": "LET facts = (FOR n IN @nodes LIMIT @top_k RETURN DOCUMENT(n)) ... SORT f.value DESC ...",  # ln:57
```

- a `collection` to search, with `search_modes`: keywords (BM25) and/or vectors,
- an AQL `template` that receives the hits as `@nodes`. Ours ranks the companies per metric (LLMs are unreliable at sorting numbers) and walks `ReportedIn` to the source 10-K,
- a `description` that tells the planner when the tool fits a question.

A query names it with `query_type: 4` and `custom_tools: ["financial_facts_v1"]`. To change the retriever, edit `TOOL` in `main.py` and run the step again, with no redeploy.

![How the custom retriever answers](../docs/images/custom_retriever.png)

## The result

*"Rank all seven companies by revenue"*: the custom retriever ranks **all seven** correctly (Amazon $716.9B, Apple $416.2B, Alphabet $402.8B, Microsoft $281.7B, Meta $201.0B, NVIDIA $130.5B, Tesla $94.8B). The step-4 retriever found three.

*"Who spent the most on capital expenditures?"*: the custom retriever answers **Amazon, $131,819 million**, with all seven figures. The step-4 retriever named Alphabet, which is wrong.

## Watch out

Custom data needs a **`partition_id`**. The retriever filters every search hit by partition, so documents without one are silently dropped. Each fact carries the `partition_id` of the filing it's linked to. The retriever also **routes** each question to the three partitions it thinks fit best, and those are often not the ones the facts are in, so the facts get filtered out. The tool sets `auto_select_partitions: false` in its `config`, so it searches every partition wherever it runs, including Deep Search in the web UI. Step 5's request sends it too.

**The full walkthrough** (the recipe, the AQL, side-by-side answers, and what we learned building it) is in the guide: [Step 5](../README.md#step-5--add-a-custom-retriever-for-exact-figures).

**Next:** [step 6](../6_teardown/) removes everything when you're done.
