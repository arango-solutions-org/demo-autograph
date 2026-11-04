# Step 4: ask questions with the built-in retriever

**Goal:** deploy the **retriever** (AutoRAG) and ask it questions from a command line that people and LLM agents can both use.

```bash
cd demos/autograph/4_base_retriever
source _run.sh                                       # deploy (or check), then ask three sample questions
source _run.sh ask "QUESTION" --mode local           # one question: local | global | unified (default)
source _run.sh ask "QUESTION" --json                 # the same, as one JSON object
source _run.sh chat                                  # interactive; start a line with global: to switch modes
```

## What the retriever is

A second service, in its own container, that turns a question into an answer. It holds the question-answering code and its model settings, **but no data**. For every question it embeds the question, searches and traverses the graph in ArangoDB, and has the chat model write the answer from what it found. Its embedding model must be the one step 2 used. See [What runs where](../README.md#what-runs-where) for why it's a separate container.

| Mode | Starts from | Best for |
|---|---|---|
| **LOCAL** | the entities named in the question, then their relationships and passages | a specific fact about a specific thing |
| **GLOBAL** | the community reports from step 3 | themes across all the filings |
| **UNIFIED** | vector search over chunks, plus graph context | anything: the default |

## For scripts and LLM agents

`ask` prints only the answer on stdout, and everything else goes to stderr. With `--json`:

```json
{"question": "What were Apple's total net sales in fiscal 2025?", "mode": "unified",
 "answer": "... Apple’s **total net sales** in fiscal **2025** were **$416.161 billion** ...",
 "run_id": "0b885fd5-..."}
```

An agent can call `../venv/bin/python main.py ask "..." --json` as a tool. `run_id` points to the logged query in `SEC10K_py_Runs`.

## Where it struggles

Comparing one figure across all seven companies, such as *"Rank all seven companies by revenue"*. It found three of seven, because vector search returns only a handful of chunks. [Step 5](../5_custom_retriever/) fixes that.

**The full walkthrough** (real answers in all three modes, and why they differ) is in the guide: [Step 4](../README.md#step-4--ask-questions-with-the-built-in-retriever).
