# Step 4: ask questions with the built-in retriever

**Goal:** deploy the **retriever** (AutoRAG) and ask it questions.

```bash
cd demos/autograph/4_base_retriever
source _run.sh            # deploy (or check), then ask the questions in main.py
```

## What the retriever is

A second service, in its own container, that turns a question into an answer. It holds the question-answering code and its model settings, **but no data**. For every question it embeds the question, searches and traverses the graph in ArangoDB, and has the chat model write the answer from what it found. Its embedding model must be the one step 2 used. See [What runs where](../README.md#what-runs-where) for why it's a separate container.

| Mode | Starts from | Best for |
|---|---|---|
| **LOCAL** | the entities named in the question, then their relationships and passages | a specific fact about a specific thing |
| **GLOBAL** | the community reports from step 3 | themes across all the filings |
| **UNIFIED** | vector search over chunks, plus graph context | anything: the default |

## What `main.py` does, in order

### 1. Deploy the retriever (or reuse the one running)

```python
if not project.autorag.list():                                          # ln:28
    project.autorag.deploy(chat_model="gpt-5.4-mini", embedding_model="text-embedding-3-small",  # ln:34
                           chat_secret_profile_id=..., embedding_secret_profile_id=..., ...)
retriever = project.autorag.list()[0]                                   # ln:42
retriever.wait_until_ready(timeout=600)                                 # ln:43
```

It reuses the OpenAI key stored in step 2, and **must** use the same embedding model as AutoGraph: questions are compared with the vectors built in steps 2 and 3.

### 2. Ask, one question per mode

```python
QUESTIONS = [(QueryType.LOCAL, "Who does NVIDIA name as its competitors?"), ...]   # ln:15
for mode, question in QUESTIONS:                                        # ln:48
    answer = retriever.ask(question, query_type=mode,                   # ln:50
                           response_instructions="Answer in at most 150 words.", show_citations=False)
```

One call per question. To ask your own, add them to `QUESTIONS`. Every question is logged in `sec_filings_Runs`, with its configuration and timing.

## Where it struggles

Comparing one figure across all seven companies, such as *"Rank all seven companies by revenue"*. It found three of seven, because vector search returns only a handful of chunks. [Step 5](../5_custom_retriever/) fixes that.

**The full walkthrough** (real answers in all three modes, and why they differ) is in the guide: [Step 4](../README.md#step-4--ask-questions-with-the-built-in-retriever).
