"""
Step 5: add a CUSTOM RETRIEVER for exact financial figures.

The knowledge graph is built from text, and text is great for "why" and "how"
questions. It is weak at "how much, for each company": a figure is buried in a
1,200-token chunk, and a search for "revenue" misses a filing that says "net sales".

The SEC publishes every reported figure as structured XBRL data. This step:
  1. loads a few key figures for each company into a `FinancialFacts` collection,
     and links each fact to its 10-K in the knowledge graph (`ReportedIn` edges),
  2. has AutoGraph embed the facts with the project's embedding model,
  3. registers a custom retriever: a document in the `Tools` collection that tells
     the retriever service how to search the facts and which AQL to run on them.

A custom retriever is not a new container. It's a recipe stored in the database
and run by the retriever service you deployed in step 4.

    python main.py                              load (or check) everything, then compare answers
    python main.py ask "QUESTION" [--json]      ask with the custom retriever
    python main.py ask "QUESTION" --compare     also show the step-4 (unified) answer
    python main.py chat                         ask questions interactively
"""
import argparse
import datetime as dt
import json
import sys
import urllib.request
from pathlib import Path

from arango_ai_sdk.models import QueryType

# The settings and helpers shared by every step are in demo_shared_tools.py,
# in the folder above this one.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from demo_shared_tools import (
    ANSWER_STYLE,
    PROJECT_NAME,
    SEC_USER_AGENT,
    ask_retriever,
    connect_ai,
    connect_db,
    get_project,
    load_settings,
    log,
    parse_filing_title,
    sec_contact_email,
)


# =============================================================================
# Settings for this step
# =============================================================================
#
# DB_NAME, PROJECT_NAME, the models etc. are shared by every step:
# see demo_shared_tools.py.

# Our own collections: no project prefix, so AutoGraph never touches them.
#
# FACTS holds one document per reported figure.
FACTS = "FinancialFacts"

# EDGES links each fact -> the 10-K document it comes from.
EDGES = "ReportedIn"

# The ID of our custom retriever (its key in the `Tools` collection).
TOOL_ID = "financial_facts_v1"


# -----------------------------------------------------------------------------
# Which figures to load from the SEC
# -----------------------------------------------------------------------------

# SEC's company IDs (CIK), by ticker.
CIKS = {
    "AAPL": 320193,
    "AMZN": 1018724,
    "GOOGL": 1652044,
    "META": 1326801,
    "MSFT": 789019,
    "NVDA": 1045810,
    "TSLA": 1318605,
}

# The XBRL tags behind each figure.
#
# Companies tag the same idea differently (Apple "net sales" vs Alphabet
# "revenues"), so each figure lists the tags to try, plus the everyday words
# people use for it.
#
#   metric name: ([XBRL tags to try, in order], "everyday words for it")
METRICS = {
    "Revenue": (
        [
            "Revenues",
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "SalesRevenueNet",
        ],
        "total revenue, net sales, sales, top line",
    ),
    "Net income": (
        ["NetIncomeLoss"],
        "net income, profit, earnings, bottom line",
    ),
    "Operating income": (
        ["OperatingIncomeLoss"],
        "operating income, operating profit, EBIT",
    ),
    "Research and development expense": (
        ["ResearchAndDevelopmentExpense"],
        "R&D, research and development spending",
    ),
    "Capital expenditures": (
        [
            "PaymentsToAcquirePropertyPlantAndEquipment",
            "PaymentsToAcquireProductiveAssets",
        ],
        "capex, capital spending, purchases of property and equipment, data center investment",
    ),
    "Operating cash flow": (
        ["NetCashProvidedByUsedInOperatingActivities"],
        "cash from operations, operating cash flow",
    ),
    "Cash and cash equivalents": (
        ["CashAndCashEquivalentsAtCarryingValue"],
        "cash, cash on hand",
    ),
    "Total assets": (
        ["Assets"],
        "total assets, balance sheet size",
    ),
    "Diluted EPS": (
        ["EarningsPerShareDiluted"],
        "earnings per share, EPS",
    ),
    "Share repurchases": (
        ["PaymentsForRepurchaseOfCommonStock"],
        "buybacks, stock repurchases",
    ),
}


# -----------------------------------------------------------------------------
# The custom retriever
# -----------------------------------------------------------------------------

# The retriever service runs it in three stages:
#   1. search `collection` for the question, lexically (BM25 words) and
#      semantically (vectors),
#   2. hand the top_k hits to the AQL template as @nodes; the template walks
#      the graph from each fact to the 10-K it came from,
#   3. give the template's rows to the chat model to write the answer.
#
# The planner reads `description` to decide when this tool fits a question.
TOOL = {
    "_key": TOOL_ID,
    "tool_id": TOOL_ID,
    "tool_type": "custom_retriever",

    "description": (
        "Exact reported financial figures (revenue, net income, operating income, R&D, capital "
        "expenditures, operating cash flow, cash, total assets, diluted EPS, share repurchases) for "
        "Apple, Amazon, Alphabet, Meta, Microsoft, NVIDIA and Tesla, from their latest 10-K XBRL data. "
        "Best for questions asking how much, or comparing and ranking the companies by a number."
    ),

    "config": {
        # Stage 1: where to search, and how.
        "collection": FACTS,
        "search_modes": [
            {"type": "lexical", "field": "text", "weight": 0.5},
            {"type": "semantic", "field": "text_embedding", "weight": 0.5},
        ],
        "top_k": 30,

        # Stage 3: how the chat model should write the answer.
        "show_citations": False,
        "response_instructions": (
            "Use the figures exactly as given. Name the company and fiscal year for each. "
            "When ranking, sort by the numbers and double-check the order. "
            "If a company has no figure, say it does not report one under that name."
        ),

        # Stage 2: the AQL run on the search hits.
        "aql_config": {
            # LLMs are unreliable at sorting numbers, so the AQL ranks the companies per metric.
            "template": """
                LET facts = (FOR n IN @nodes RETURN DOCUMENT(n))
                FOR metric IN UNIQUE(facts[*].metric)
                  LET ranked = (FOR f IN facts FILTER f.metric == metric SORT f.value DESC RETURN f)
                  FOR i IN 0..LENGTH(ranked) - 1
                    LET fact = ranked[i]
                    LET filing = FIRST(FOR doc IN 1 OUTBOUND fact @@relations_collection RETURN doc)
                    RETURN {metric: metric, rank: i + 1, company: fact.company, value: fact.value_text,
                            fiscal_year_ended: fact.period_end, source: filing.file_name}""",
            "relations_collection": EDGES,
            "bind_params": {},
        },
    },
}

# The questions asked (with both retrievers) when running `python main.py`.
SAMPLE_QUESTIONS = [
    "Rank all seven companies by revenue in their latest fiscal year.",
    "Which company spent the most on capital expenditures, and how much did each of them spend?",
]


# =============================================================================
# The work, one function per stage
# =============================================================================

# -----------------------------------------------------------------------------
# 1. Load the facts and link them into the graph
# -----------------------------------------------------------------------------
def filings_in_graph(db):
    """
    Find each 10-K in the knowledge graph.

    Returns {ticker: (company, fiscal year end, Document _id, partition)},
    read from the title line step 1 put on every file.
    """
    filings = {}

    # The first line of each document is its title.
    aql = (
        f"FOR d IN {PROJECT_NAME}_Documents "
        "RETURN {id: d._id, partition: d.partition_id, title: FIRST(SPLIT(d.content, '\\n'))}"
    )

    for doc in db.aql.execute(aql):
        # e.g. "# Apple Inc. (AAPL) Form 10-K, fiscal year ended 2025-09-27"
        title = parse_filing_title(doc["title"])

        if title:
            company, ticker, end = title
            filings[ticker] = (company, end, doc["id"], doc["partition"])

    return filings


def annual_value(sec_facts, tags, period_end):
    """
    The value a 10-K reported for the fiscal year ending on period_end,
    for the first tag found.

    Returns (value, unit, tag), or None if no tag has one.
    """
    for tag in tags:
        units = sec_facts.get(tag, {}).get("units", {})

        for unit, entries in units.items():
            for e in entries:
                # Only figures from a 10-K, for the year we want.
                if e.get("form") != "10-K" or e["end"] != period_end:
                    continue

                # A flow (revenue...), not a balance (cash...): must cover a full year.
                if "start" in e:
                    days = (
                        dt.date.fromisoformat(e["end"])
                        - dt.date.fromisoformat(e["start"])
                    ).days

                    if not 350 <= days <= 380:
                        continue

                return e["val"], unit, tag

    return None


def load_facts(db):
    log("== 1. Load financial facts from SEC XBRL data and link them to the 10-Ks")

    # Create our two collections, if needed: the facts, and the edges to the 10-Ks.
    for name, edge in ((FACTS, False), (EDGES, True)):
        if not db.has_collection(name):
            db.create_collection(name, edge=edge)

    # The 10-Ks the facts will be linked to.
    filings = filings_in_graph(db)

    if not filings:
        sys.exit("No 10-K documents in the knowledge graph. Run step 3 first.")

    # The SEC requires a contact email from anyone downloading its data.
    email = sec_contact_email()

    facts = []
    edges = []

    for ticker, (company, end, doc_id, partition) in sorted(filings.items()):
        # Download every figure this company has reported.
        # The SEC (not Arango) asks every caller to identify itself with a name and email.
        url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{CIKS[ticker]:010d}.json"
        request = urllib.request.Request(
            url,
            headers={"User-Agent": f"{SEC_USER_AGENT} {email}"},
        )
        sec_facts = json.load(urllib.request.urlopen(request))["facts"]["us-gaap"]

        # Pick out the figures we want, for the year of the 10-K in the graph.
        for metric, (tags, also_called) in METRICS.items():
            found = annual_value(sec_facts, tags, end)

            if not found:
                continue

            value, unit, tag = found

            # Per-share figures in dollars, everything else in millions.
            if "/shares" in unit:
                value_text = f"${value:,.2f} per share"
            else:
                value_text = f"${value / 1e6:,.0f} million"

            key = f"{ticker}_{tag}_{end}"

            # The fact itself.
            facts.append({
                "_key": key,
                "ticker": ticker,
                "company": company,
                "metric": metric,
                "period_end": end,
                "value": value,
                "unit": unit,
                "value_text": value_text,
                "xbrl_tag": tag,

                # The retriever only searches the partitions relevant to a question, and filters
                # every hit by this field. A fact belongs to the partition of its filing.
                "partition_id": partition,

                # The text that gets searched (and embedded): the fact in words, plus synonyms.
                "text": (
                    f"{company} ({ticker}) {metric} for the fiscal year ended {end}: {value_text}. "
                    f"Also called: {also_called}."
                ),
            })

            # The edge from the fact to its 10-K.
            edges.append({
                "_key": key,
                "_from": f"{FACTS}/{key}",
                "_to": doc_id,
            })

    # Save everything.
    # overwrite_mode="update": existing facts get the new values merged in and keep their embedding.
    db.collection(FACTS).insert_many(facts, overwrite_mode="update")
    db.collection(EDGES).insert_many(edges, overwrite_mode="update")

    log(
        f"   {len(facts)} facts for {len(filings)} companies in `{FACTS}`, "
        f"each linked to its 10-K by `{EDGES}`"
    )


# -----------------------------------------------------------------------------
# 2. Embed them with the project's model
# -----------------------------------------------------------------------------
def embed_facts(ai, project):
    log("== 2. Embed the facts (AutoGraph, with the same model as the rest of the graph)")

    # AutoGraph's endpoint that embeds one field of every document in a collection.
    path = f"{project.autograph.service_path.rstrip('/')}/v1/embed-field-in-collection"

    result = ai.communication.send_request(
        "post",
        path,
        data={"collection": FACTS, "field": "text"},
    )

    log(
        f"   {result.get('documentsUpdated', 0)} embedded, "
        f"{result.get('documentsSkipped', 0)} already were "
        f"-> field `{result.get('embeddingField', 'text_embedding')}` with a vector index"
    )


# -----------------------------------------------------------------------------
# 3. Register the custom retriever
# -----------------------------------------------------------------------------
def install_tool(db):
    log(f"== 3. Register the custom retriever `{TOOL_ID}` in the `Tools` collection")

    if not db.has_collection("Tools"):
        db.create_collection("Tools")

    # Always write the latest version of the recipe.
    db.collection("Tools").insert(TOOL, overwrite=True)

    log("   done: it's a document, so changing the retriever is just editing TOOL and re-running")


# -----------------------------------------------------------------------------
# Asking questions
# -----------------------------------------------------------------------------
def ask_custom(ai, retriever, question):
    """
    Ask with our custom retriever. Returns (answer, run_id).

    CUSTOM queries (query_type 4) name the tools to run. The SDK's ask()
    doesn't support them yet, so we call the retriever's REST endpoint directly.
    """
    answer = ai.communication.send_request(
        "post",
        f"{retriever.service_path.rstrip('/')}/v1/graphrag-query",
        data={
            "query": question,
            "query_type": 4,
            "custom_tools": [TOOL_ID],
            "response_instructions": ANSWER_STYLE,
            "show_citations": False,
        },
    )

    return answer["result"].strip(), answer.get("run_id")


def ask_base(retriever, question):
    """Ask with the step-4 retriever (unified query), for comparison."""
    return ask_retriever(retriever, question, QueryType.UNIFIED)[0]


# =============================================================================
# Main
# =============================================================================

def main():
    # --- Command line ----------------------------------------------------------
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command")

    # `python main.py ask "QUESTION" [--json] [--compare]`
    one = sub.add_parser("ask", help="ask one question with the custom retriever")
    one.add_argument("question")
    one.add_argument("--json", action="store_true", help="print the answer as JSON")
    one.add_argument("--compare", action="store_true", help="also show the step-4 (unified) answer")

    # `python main.py chat`
    sub.add_parser("chat", help="ask questions interactively")

    args = parser.parse_args()

    # --- Load settings and connect to the AI Suite ----------------------------
    verify = load_settings()
    ai = connect_ai(verify)

    project = get_project(ai, "Run steps 2 to 4 first.")

    # The custom retriever runs inside the retriever service from step 4.
    retrievers = project.autorag.list()

    if not retrievers:
        sys.exit("No retriever yet. Run step 4 first: the custom retriever runs inside it.")

    retriever = retrievers[0]

    # --- `ask`: one question ---------------------------------------------------
    if args.command == "ask":
        answer, run_id = ask_custom(ai, retriever, args.question)

        if args.json:
            print(json.dumps({
                "question": args.question,
                "retriever": TOOL_ID,
                "answer": answer,
                "run_id": run_id,
            }))
        else:
            print(answer)

        if args.compare:
            print(
                "\n--- step 4 (unified) answer ---\n"
                f"{ask_base(retriever, args.question)}"
            )

    # --- `chat`: questions until an empty line ---------------------------------
    elif args.command == "chat":
        log("Ask about the companies' financial figures. An empty line quits.")

        while question := input("\n? ").strip():
            print(ask_custom(ai, retriever, question)[0])

    # --- No command: build everything, then compare the two retrievers ---------
    else:
        db = connect_db(verify)

        load_facts(db)
        embed_facts(ai, project)
        install_tool(db)

        # Ask each sample question with both retrievers, side by side.
        for question in SAMPLE_QUESTIONS:
            print(f"\n\033[1mQ: {question}\033[0m")

            print(
                f"\n\033[1m-- custom retriever ({TOOL_ID}):\033[0m\n"
                f"{ask_custom(ai, retriever, question)[0]}"
            )

            print(
                "\n\033[1m-- step 4 retriever (unified):\033[0m\n"
                f"{ask_base(retriever, question)}"
            )

        log('\nTry your own:  python main.py ask "Which company has the most cash?" --compare')


if __name__ == "__main__":
    main()
