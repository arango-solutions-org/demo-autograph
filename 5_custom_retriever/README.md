# Step 5: add a custom retriever for exact figures

**Goal:** answer "how much" questions exactly, for every company, by adding structured financial data to the graph and a **custom retriever** that searches it.

```bash
cd demos/autograph/5_custom_retriever
source _run.sh                                   # load (or check) everything, then compare answers
source _run.sh ask "QUESTION" [--json]           # ask with the custom retriever
source _run.sh ask "QUESTION" --compare          # also show the step-4 answer
source _run.sh chat
```

## What it does

1. **Loads facts.** Ten key figures per company (revenue, net income, capex, R&D, cash, ...) from SEC's XBRL API, for the fiscal year of each filing in the graph, into a `FinancialFacts` collection. That's 67 facts in all. Like step 1, this needs `MY_EMAIL` in `.env`: the SEC (not Arango) asks every caller for a contact email.
2. **Links them into the graph.** It adds a `ReportedIn` edge from each fact to its 10-K in `SEC10K_py_Documents`.
3. **Embeds them** with the project's model, via AutoGraph's `embed-field-in-collection` endpoint.
4. **Registers the custom retriever** `financial_facts_v1`: one document in the `Tools` collection.

## What a custom retriever is

**Not a new container.** It's a recipe, stored as a document, that the retriever from step 4 runs. The recipe has three parts:

- a `collection` to search, with `search_modes`: keywords (BM25) and/or vectors,
- an AQL `template` that receives the hits as `@nodes`. Ours ranks the companies per metric (LLMs are unreliable at sorting numbers) and walks `ReportedIn` to the source 10-K,
- a `description` that tells the planner when the tool fits a question.

A query names it with `query_type: 4` and `custom_tools: ["financial_facts_v1"]`. To change the retriever, edit `TOOL` in `main.py` and run the step again, with no redeploy.

![How the custom retriever answers](../docs/images/custom_retriever.png)

## The result

*"Rank all seven companies by revenue"*: the custom retriever ranks **all seven** correctly (Amazon $716.9B, Apple $416.2B, Alphabet $402.8B, Microsoft $281.7B, Meta $201.0B, NVIDIA $130.5B, Tesla $94.8B). The step-4 retriever found three.

*"Who spent the most on capital expenditures?"*: the custom retriever answers **Amazon, $131,819 million**, with all seven figures. The step-4 retriever named Alphabet, which is wrong.

## Watch out

Custom data needs a **`partition_id`**. The retriever filters every search hit by partition, so documents without one are silently dropped. Each fact carries the `partition_id` of the filing it's linked to.

**The full walkthrough** (the recipe, the AQL, side-by-side answers, and what we learned building it) is in the guide: [Step 5](../README.md#step-5--add-a-custom-retriever-for-exact-figures).

**Next:** [step 6](../6_teardown/) removes everything when you're done.
