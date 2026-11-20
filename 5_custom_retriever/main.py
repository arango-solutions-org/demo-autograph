"""
Step 5: add a CUSTOM RETRIEVER for exact financial figures.

The knowledge graph is built from text: great for "why" and "how", weak at "how much,
for each company". The SEC publishes every reported figure as structured XBRL data, so:
  1. load key figures into a `FinancialFacts` collection, each linked to its 10-K (`ReportedIn` edges),
  2. have AutoGraph embed the facts with the project's embedding model,
  3. register a custom retriever: a document in `Tools` telling the step-4 retriever service
     how to search the facts and which AQL to run on them. No new container: it's a recipe in the database.

    python main.py                              load everything, then compare both retrievers
    python main.py ask "QUESTION" [--json]      ask with the custom retriever
    python main.py ask "QUESTION" --compare     also show the step-4 (unified) answer
    python main.py chat                         ask interactively
"""
import os, sys, re, json, datetime, urllib.request, fupi
from arango_ai_sdk.models import QueryType
from demo_shared_tools import *  # PROJECT_NAME, ANSWER_STYLE, FILING_TITLE, SEC_USER_AGENT, connect_db/ai ...

FACTS, EDGES = "FinancialFacts", "ReportedIn"  # our own collections (no project prefix: AutoGraph never touches them)
TOOL_ID = "financial_facts_v1"                 # the custom retriever's key in the `Tools` collection
CIKS = {"AAPL": 320193, "AMZN": 1018724, "GOOGL": 1652044, "META": 1326801,  # SEC company IDs
        "MSFT": 789019, "NVDA": 1045810, "TSLA": 1318605}

# metric: ([XBRL tags to try, in order], "everyday words for it")  -- companies tag the same idea differently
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

# The custom retriever. The retriever service runs it in 3 stages:
#   1. search `collection` lexically (BM25) + semantically (vectors),  2. run the AQL template on the
#   top_k hits (@nodes), walking each fact to its 10-K,  3. give the rows to the chat model to write the answer.
TOOL = {
    "_key": TOOL_ID, "tool_id": TOOL_ID, "tool_type": "custom_retriever",
    "description": (  # the planner reads this to decide when the tool fits a question
        "Exact reported financial figures (revenue, net income, operating income, R&D, capital "
        "expenditures, operating cash flow, cash, total assets, diluted EPS, share repurchases) for "
        "Apple, Amazon, Alphabet, Meta, Microsoft, NVIDIA and Tesla, from their latest 10-K XBRL data. "
        "Best for questions asking how much, or comparing and ranking the companies by a number."),
    "config": {
        "collection": FACTS,                                                   # stage 1
        "search_modes": [{"type": "lexical", "field": "text", "weight": 0.5},
                         {"type": "semantic", "field": "text_embedding", "weight": 0.5}],
        "top_k": 30,
        "aql_config": {                                                        # stage 2 (AQL ranks: LLMs sort numbers badly)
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
        "show_citations": False,                                               # stage 3
        "response_instructions": ("Use the figures exactly as given. Name the company and fiscal year for each. "
                                  "When ranking, sort by the numbers and double-check the order. "
                                  "If a company has no figure, say it does not report one under that name."),
    },
}

SAMPLE_QUESTIONS = [
    "Rank all seven companies by revenue in their latest fiscal year.",
    "Which company spent the most on capital expenditures, and how much did each of them spend?",
]


def annual_value(sec_facts, tags, period_end):
    """(value, unit, tag) a 10-K reported for the fiscal year ending period_end, for the first tag found."""
    for tag in tags:
        for unit, entries in sec_facts.get(tag, {}).get("units", {}).items():
            for e in entries:
                full_year = "start" not in e or 350 <= (datetime.date.fromisoformat(e["end"]) - datetime.date.fromisoformat(e["start"])).days <= 380
                if e.get("form") == "10-K" and e["end"] == period_end and full_year:  # flows (revenue) must span a year
                    return e["val"], unit, tag


def load_facts(db):
    """Download each company's XBRL figures from the SEC and link them to its 10-K in the knowledge graph."""
    heading("1. Load financial facts from SEC XBRL data and link them to the 10-Ks")
    for name, edge in ((FACTS, False), (EDGES, True)):
        if not db.has_collection(name):
            db.create_collection(name, edge=edge)

    facts, edges = [], []
    for doc in db.aql.execute(f"""FOR d IN {PROJECT_NAME}_Documents LET title = FIRST(SPLIT(d.content, '\\n'))
                                  FILTER CONTAINS(title, ' Form 10-K, ')   // only the 10-Ks, not the other filings
                                  RETURN {{id: d._id, partition: d.partition_id, title}}"""):
        company, ticker, end = re.match(FILING_TITLE, doc["title"]).groups()  # the title line step 1 wrote
        url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{CIKS[ticker]:010d}.json"
        request = urllib.request.Request(url, headers={"User-Agent": f"{SEC_USER_AGENT} {os.environ['MY_EMAIL']}"})  # SEC asks for a contact email
        sec_facts = json.load(urllib.request.urlopen(request))["facts"]["us-gaap"]

        for metric, (tags, also_called) in METRICS.items():
            if not (found := annual_value(sec_facts, tags, end)):
                continue
            value, unit, tag = found
            value_text = f"${value:,.2f} per share" if "/shares" in unit else f"${value / 1e6:,.0f} million"
            key = f"{ticker}_{tag}_{end}"
            facts.append({"_key": key, "ticker": ticker, "company": company, "metric": metric, "period_end": end,
                          "value": value, "unit": unit, "value_text": value_text, "xbrl_tag": tag,
                          "partition_id": doc["partition"],  # the retriever filters hits by partition
                          "text": f"{company} ({ticker}) {metric} for the fiscal year ended {end}: {value_text}. Also called: {also_called}."})
            edges.append({"_key": key, "_from": f"{FACTS}/{key}", "_to": doc["id"]})  # fact -> its 10-K

    db.collection(FACTS).insert_many(facts, overwrite_mode="update")  # "update": re-runs keep existing embeddings
    db.collection(EDGES).insert_many(edges, overwrite_mode="update")
    print(f"   {len(facts)} facts in `{FACTS}`, each linked to its 10-K by `{EDGES}`")


def ask_custom(question):
    """Ask with our custom retriever: query_type 4 (CUSTOM). Not in the SDK's ask() yet, so REST."""
    answer = ai.communication.send_request("post", f"{retriever.service_path.rstrip('/')}/v1/graphrag-query", data={
        "query": question, "query_type": 4, "custom_tools": [TOOL_ID],
        "response_instructions": ANSWER_STYLE, "show_citations": False})
    return answer["result"].strip(), answer.get("run_id")


def ask_base(question):
    """Ask the step-4 way (unified), for comparison."""
    return retriever.ask(question, query_type=QueryType.UNIFIED, response_instructions=ANSWER_STYLE, show_citations=False).result.strip()


args = sys.argv[1:]
command = args[0] if args else None  # None | "ask" | "chat"
ai = connect_ai()
project = ai.project.get(project_name=PROJECT_NAME)
retriever = project.autorag.list()[0]  # the custom retriever runs inside the step-4 retriever service

if command == "ask":
    question = args[1]
    answer, run_id = ask_custom(question)
    print(json.dumps({"question": question, "retriever": TOOL_ID, "answer": answer, "run_id": run_id}) if "--json" in args else answer)
    if "--compare" in args:
        print(f"\n--- step 4 (unified) answer ---\n{ask_base(question)}")

elif command == "chat":  # an empty line quits
    print("Ask about the companies' financial figures. An empty line quits.")
    while question := input("\n? ").strip():
        print(ask_custom(question)[0])

else:  # no arguments: build everything, then compare both retrievers
    db = connect_db()
    load_facts(db)

    heading("2. Embed the facts (AutoGraph, with the same model as the rest of the graph)")
    result = ai.communication.send_request("post", f"{project.autograph.service_path.rstrip('/')}/v1/embed-field-in-collection",
                                           data={"collection": FACTS, "field": "text"})  # adds `text_embedding` + a vector index
    print(f"   {result.get('documentsUpdated', 0)} embedded, {result.get('documentsSkipped', 0)} already were")

    heading(f"3. Register the custom retriever `{TOOL_ID}` in the `Tools` collection")
    if not db.has_collection("Tools"):
        db.create_collection("Tools")
    db.collection("Tools").insert(TOOL, overwrite=True)  # it's a document: edit TOOL and re-run to change it

    for question in SAMPLE_QUESTIONS:
        print(f"\n\033[1mQ: {question}\033[0m")
        print(f"\n\033[1m-- custom retriever ({TOOL_ID}):\033[0m\n{ask_custom(question)[0]}")
        print(f"\n\033[1m-- step 4 retriever (unified):\033[0m\n{ask_base(question)}")
    print('\nTry your own:  python main.py ask "Which company has the most cash?" --compare')
