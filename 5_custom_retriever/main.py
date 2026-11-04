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
import os
import re
import sys
import urllib.request
from pathlib import Path

from arango import ArangoClient
from arango_ai_sdk import ArangoAIClient
from arango_ai_sdk.exceptions import ProjectNotFoundError
from arango_ai_sdk.models import QueryType
from dotenv import load_dotenv

# --- Settings (the same names are used in every step) ------------------------
DB_NAME = "sec_filings_py"
PROJECT_NAME = "SEC10K_py"
FACTS = "FinancialFacts"   # our own collections: no project prefix, so AutoGraph never touches them
EDGES = "ReportedIn"       # fact -> the 10-K document it comes from
TOOL_ID = "financial_facts_v1"
ANSWER_STYLE = "Answer in at most 150 words."

# SEC's company IDs (CIK) and the XBRL tags behind each figure. Companies tag the
# same idea differently (Apple "net sales" vs Alphabet "revenues"), so each figure
# lists the tags to try, plus the everyday words people use for it.
CIKS = {"AAPL": 320193, "AMZN": 1018724, "GOOGL": 1652044, "META": 1326801,
        "MSFT": 789019, "NVDA": 1045810, "TSLA": 1318605}
METRICS = {
    "Revenue": (["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"],
                "total revenue, net sales, sales, top line"),
    "Net income": (["NetIncomeLoss"], "net income, profit, earnings, bottom line"),
    "Operating income": (["OperatingIncomeLoss"], "operating income, operating profit, EBIT"),
    "Research and development expense": (["ResearchAndDevelopmentExpense"], "R&D, research and development spending"),
    "Capital expenditures": (["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
                             "capex, capital spending, purchases of property and equipment, data center investment"),
    "Operating cash flow": (["NetCashProvidedByUsedInOperatingActivities"], "cash from operations, operating cash flow"),
    "Cash and cash equivalents": (["CashAndCashEquivalentsAtCarryingValue"], "cash, cash on hand"),
    "Total assets": (["Assets"], "total assets, balance sheet size"),
    "Diluted EPS": (["EarningsPerShareDiluted"], "earnings per share, EPS"),
    "Share repurchases": (["PaymentsForRepurchaseOfCommonStock"], "buybacks, stock repurchases"),
}

# The custom retriever. The retriever service runs it in three stages:
#   1. search `collection` for the question, lexically (BM25 words) and semantically (vectors),
#   2. hand the top_k hits to the AQL template as @nodes; the template walks the graph
#      from each fact to the 10-K it came from,
#   3. give the template's rows to the chat model to write the answer.
# The planner reads `description` to decide when this tool fits a question.
TOOL = {
    "_key": TOOL_ID,
    "tool_id": TOOL_ID,
    "tool_type": "custom_retriever",
    "description": "Exact reported financial figures (revenue, net income, operating income, R&D, capital "
                   "expenditures, operating cash flow, cash, total assets, diluted EPS, share repurchases) for "
                   "Apple, Amazon, Alphabet, Meta, Microsoft, NVIDIA and Tesla, from their latest 10-K XBRL data. "
                   "Best for questions asking how much, or comparing and ranking the companies by a number.",
    "config": {
        "collection": FACTS,
        "search_modes": [{"type": "lexical", "field": "text", "weight": 0.5},
                         {"type": "semantic", "field": "text_embedding", "weight": 0.5}],
        "top_k": 30,
        "show_citations": False,
        "response_instructions": "Use the figures exactly as given. Name the company and fiscal year for each. "
                                 "When ranking, sort by the numbers and double-check the order. "
                                 "If a company has no figure, say it does not report one under that name.",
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

SAMPLE_QUESTIONS = [
    "Rank all seven companies by revenue in their latest fiscal year.",
    "Which company spent the most on capital expenditures, and how much did each of them spend?",
]


def log(message):
    print(message, file=sys.stderr)  # keep stdout for answers only


# --- Connect -------------------------------------------------------------------
def load_settings():
    """Read credentials from the nearest .env file (this folder or any folder above)."""
    here = Path(__file__).resolve().parent
    for folder in (here, *here.parents):
        if (folder / ".env").is_file():
            load_dotenv(folder / ".env")
            break
    missing = [k for k in ("ARANGO_URL", "ARANGO_USERNAME", "ARANGO_PASSWORD") if not os.environ.get(k)]
    if missing:
        sys.exit(f"Missing settings: {', '.join(missing)}. Put them in a .env file (see the main README).")
    return os.environ.get("ARANGO_VERIFY_TLS", "true").lower() != "false"


# --- 1. Load the facts and link them into the graph --------------------------
def filings_in_graph(db):
    """{ticker: (company, fiscal year end, Document _id, partition)} for each 10-K in the
    knowledge graph, read from the title line step 1 put on every file."""
    filings = {}
    aql = f"FOR d IN {PROJECT_NAME}_Documents RETURN {{id: d._id, partition: d.partition_id, title: FIRST(SPLIT(d.content, '\\n'))}}"
    for doc in db.aql.execute(aql):
        match = re.match(r"# (.+) \((\w+)\) Form 10-K, fiscal year ended (\d{4}-\d{2}-\d{2})", doc["title"])
        if match:
            company, ticker, end = match.groups()
            filings[ticker] = (company, end, doc["id"], doc["partition"])
    return filings


def annual_value(sec_facts, tags, period_end):
    """The value a 10-K reported for the fiscal year ending on period_end, for the first tag found."""
    for tag in tags:
        for unit, entries in sec_facts.get(tag, {}).get("units", {}).items():
            for e in entries:
                if e.get("form") != "10-K" or e["end"] != period_end:
                    continue
                if "start" in e:  # a flow (revenue...), not a balance (cash...): must cover a full year
                    days = (dt.date.fromisoformat(e["end"]) - dt.date.fromisoformat(e["start"])).days
                    if not 350 <= days <= 380:
                        continue
                return e["val"], unit, tag
    return None


def load_facts(db):
    log("== 1. Load financial facts from SEC XBRL data and link them to the 10-Ks")
    for name, edge in ((FACTS, False), (EDGES, True)):
        if not db.has_collection(name):
            db.create_collection(name, edge=edge)
    filings = filings_in_graph(db)
    if not filings:
        sys.exit("No 10-K documents in the knowledge graph. Run step 3 first.")
    email = os.environ.get("MY_EMAIL", "").strip()
    if "@" not in email:
        sys.exit("MY_EMAIL is not set. The SEC (not Arango) requires anyone downloading its data to\n"
                 "identify themselves with a contact email: https://www.sec.gov/os/accessing-edgar-data\n"
                 "Add a line like `MY_EMAIL=you@example.com` to autograph/.env, then run again.")
    facts, edges = [], []
    for ticker, (company, end, doc_id, partition) in sorted(filings.items()):
        # The SEC (not Arango) asks every caller to identify itself with a name and email.
        url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{CIKS[ticker]:010d}.json"
        request = urllib.request.Request(url, headers={"User-Agent": f"Arango AutoGraph demo {email}"})
        sec_facts = json.load(urllib.request.urlopen(request))["facts"]["us-gaap"]
        for metric, (tags, also_called) in METRICS.items():
            found = annual_value(sec_facts, tags, end)
            if not found:
                continue
            value, unit, tag = found
            value_text = f"${value:,.2f} per share" if "/shares" in unit else f"${value / 1e6:,.0f} million"
            key = f"{ticker}_{tag}_{end}"
            facts.append({
                "_key": key, "ticker": ticker, "company": company, "metric": metric, "period_end": end,
                "value": value, "unit": unit, "value_text": value_text, "xbrl_tag": tag,
                # The retriever only searches the partitions relevant to a question, and filters
                # every hit by this field. A fact belongs to the partition of its filing.
                "partition_id": partition,
                # The text that gets searched (and embedded): the fact in words, plus synonyms.
                "text": f"{company} ({ticker}) {metric} for the fiscal year ended {end}: {value_text}. "
                        f"Also called: {also_called}.",
            })
            edges.append({"_key": key, "_from": f"{FACTS}/{key}", "_to": doc_id})
    # overwrite_mode="update": existing facts get the new values merged in and keep their embedding.
    db.collection(FACTS).insert_many(facts, overwrite_mode="update")
    db.collection(EDGES).insert_many(edges, overwrite_mode="update")
    log(f"   {len(facts)} facts for {len(filings)} companies in `{FACTS}`, each linked to its 10-K by `{EDGES}`")


# --- 2. Embed them with the project's model ------------------------------------
def embed_facts(ai, project):
    log("== 2. Embed the facts (AutoGraph, with the same model as the rest of the graph)")
    path = f"{project.autograph.service_path.rstrip('/')}/v1/embed-field-in-collection"
    result = ai.communication.send_request("post", path, data={"collection": FACTS, "field": "text"})
    log(f"   {result.get('documentsUpdated', 0)} embedded, {result.get('documentsSkipped', 0)} already were "
        f"-> field `{result.get('embeddingField', 'text_embedding')}` with a vector index")


# --- 3. Register the custom retriever -----------------------------------------
def install_tool(db):
    log(f"== 3. Register the custom retriever `{TOOL_ID}` in the `Tools` collection")
    if not db.has_collection("Tools"):
        db.create_collection("Tools")
    db.collection("Tools").insert(TOOL, overwrite=True)  # always write the latest version of the recipe
    log("   done: it's a document, so changing the retriever is just editing TOOL and re-running")


# --- Asking --------------------------------------------------------------------
def ask_custom(ai, retriever, question):
    """CUSTOM queries (query_type 4) name the tools to run. The SDK's ask() doesn't
    support them yet, so we call the retriever's REST endpoint directly."""
    answer = ai.communication.send_request(
        "post", f"{retriever.service_path.rstrip('/')}/v1/graphrag-query",
        data={"query": question, "query_type": 4, "custom_tools": [TOOL_ID],
              "response_instructions": ANSWER_STYLE, "show_citations": False})
    return answer["result"].strip(), answer.get("run_id")


def ask_base(retriever, question):
    answer = retriever.ask(question, query_type=QueryType.UNIFIED, response_instructions=ANSWER_STYLE,
                           show_citations=False)
    return answer.result.strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command")
    one = sub.add_parser("ask", help="ask one question with the custom retriever")
    one.add_argument("question")
    one.add_argument("--json", action="store_true", help="print the answer as JSON")
    one.add_argument("--compare", action="store_true", help="also show the step-4 (unified) answer")
    sub.add_parser("chat", help="ask questions interactively")
    args = parser.parse_args()

    verify = load_settings()
    if not verify:
        import urllib3
        urllib3.disable_warnings()
    url, user, password = os.environ["ARANGO_URL"], os.environ["ARANGO_USERNAME"], os.environ["ARANGO_PASSWORD"]
    ai = ArangoAIClient(base_url=url, username=user, password=password, db_name=DB_NAME, verify=verify)
    try:
        project = ai.project.get(project_name=PROJECT_NAME)
    except ProjectNotFoundError:
        sys.exit("No project yet. Run steps 2 to 4 first.")
    retrievers = project.autorag.list()
    if not retrievers:
        sys.exit("No retriever yet. Run step 4 first: the custom retriever runs inside it.")
    retriever = retrievers[0]

    if args.command == "ask":
        answer, run_id = ask_custom(ai, retriever, args.question)
        if args.json:
            print(json.dumps({"question": args.question, "retriever": TOOL_ID, "answer": answer, "run_id": run_id}))
        else:
            print(answer)
        if args.compare:
            print(f"\n--- step 4 (unified) answer ---\n{ask_base(retriever, args.question)}")
    elif args.command == "chat":
        log("Ask about the companies' financial figures. An empty line quits.")
        while question := input("\n? ").strip():
            print(ask_custom(ai, retriever, question)[0])
    else:
        db = ArangoClient(hosts=url, verify_override=verify).db(DB_NAME, username=user, password=password)
        load_facts(db)
        embed_facts(ai, project)
        install_tool(db)
        for question in SAMPLE_QUESTIONS:
            print(f"\n\033[1mQ: {question}\033[0m")
            print(f"\n\033[1m-- custom retriever ({TOOL_ID}):\033[0m\n{ask_custom(ai, retriever, question)[0]}")
            print(f"\n\033[1m-- step 4 retriever (unified):\033[0m\n{ask_base(retriever, question)}")
        log('\nTry your own:  python main.py ask "Which company has the most cash?" --compare')


if __name__ == "__main__":
    main()
