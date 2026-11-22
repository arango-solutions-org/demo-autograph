"""
Step 5: add a CUSTOM RETRIEVER for exact financial figures.

The knowledge graph is built from text: great for "why" and "how", weak at "how much,
for each company". The SEC publishes every reported figure as structured XBRL data, so:
  1. load key figures into a `FinancialFacts` collection, each linked to its 10-K (`ReportedIn` edges),
  2. have AutoGraph embed the facts with the project's embedding model,
  3. register a custom retriever: a document in `Tools` telling the step-4 retriever service
     how to search the facts and which AQL to run on them. No new container: it's a recipe in the database.

Then it asks each question in QUESTIONS with both retrievers, side by side.
"""
import re, sys, json, datetime, urllib.request, fupi
from arango_ai_sdk.models import QueryType
from arango import ArangoClient
from arango_ai_sdk import ArangoAIClient
import setup as my  # demo settings, and your settings from .env

FILING_TITLE = r"# (.+) \((\w+)\) Form 10-K, period of report (\d{4}-\d{2}-\d{2})"  # a 10-K's title line (step 1) -> company, ticker, fiscal year end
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
        "top_k": 30, "auto_select_partitions": False,                       # search every partition, also from the UI's Deep Search
        "aql_config": {                                                        # stage 2 (AQL ranks: LLMs sort numbers badly)
            "template": """
                LET facts = (FOR n IN @nodes LIMIT @top_k RETURN DOCUMENT(n))   // must use @top_k: the service binds it, and AQL rejects unused bind params
                FOR metric IN UNIQUE(facts[*].metric)
                  LET ranked = (FOR f IN facts FILTER f.metric == metric SORT f.value DESC RETURN f)
                  LET lines = (FOR i IN 0..LENGTH(ranked) - 1   // one numbered line per company: the LLM only copies it
                    LET fact = ranked[i]
                    LET filing = FIRST(FOR doc IN 1 OUTBOUND fact @@relations_collection RETURN doc)
                    RETURN CONCAT(i + 1, ". ", fact.company, ": ", fact.value_text, " (fiscal year ended ", fact.period_end, "; ", filing.file_name, ")"))
                  RETURN {metric: metric, ranking_largest_first: lines}""",
            "relations_collection": EDGES,
            "bind_params": {"top_k": 30},                             # default, in case the service doesn't bind it
        },
        "show_citations": False,                                               # stage 3
        "response_instructions": ("Use the figures exactly as given. Name the company and fiscal year for each. "
                                  "When ranking, copy the `ranking_largest_first` list for that metric, in its order. "
                                  "If a company has no figure, say it does not report one under that name."),
    },
}

QUESTIONS = [  # asked with both retrievers; add your own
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


db = ArangoClient(hosts=my.ARANGO_URL, verify_override=my.VERIFY_TLS).db(my.ARANGO_DB_NAME, username=my.ARANGO_USERNAME, password=my.ARANGO_PASSWORD)
ai = ArangoAIClient(my.ARANGO_URL, my.ARANGO_USERNAME, my.ARANGO_PASSWORD, my.ARANGO_DB_NAME, verify=my.VERIFY_TLS)
ai.communication._client.request_timeout = 300  # answers can take over a minute; the SDK's default timeout is 60 s
project = ai.project.get(project_name=my.CDP_PROJECT_NAME)

# The custom retriever runs inside the step-4 retriever service: reuse it, or deploy one if step 4 hasn't
if not project.autorag.list():
    print("+ no retriever yet: deploying one (a new pod; this can take a few minutes) ...")
    profiles = ai.communication.send_request("get", "/_platform/acp/v1/secrets")["profiles"]
    profile_id = next(p["profileId"] for p in profiles if p["name"] == my.CDP_SECRET_NAME)  # the OpenAI key step 2 stored
    project.autorag.deploy(chat_api_provider="openai", chat_model=my.CDP_CHAT_MODEL, chat_secret_profile_id=profile_id,
                           embedding_api_provider="openai", embedding_model=my.CDP_EMBEDDING_MODEL, embedding_secret_profile_id=profile_id)
retriever = project.autorag.list()[0]
retriever.wait_until_ready(timeout=600)


# 1. Load each company's XBRL figures from the SEC, and link each fact to its 10-K in the knowledge graph
my.heading("1. Load financial facts from SEC XBRL data and link them to the 10-Ks")
for name, edge in ((FACTS, False), (EDGES, True)):
    if not db.has_collection(name):
        db.create_collection(name, edge=edge)

facts, edges = [], []
# The 10-Ks in the knowledge graph. Step 1 put the ticker and fiscal year end in each file's name
# (AAPL_10-K_2025-09-27_000079.md) and its title line; read whichever the document still has.
tenks = {}
for doc in db.aql.execute(f"""FOR d IN {my.CDP_PROJECT_NAME}_Documents
                              LET name = d.file_name || d.filename || "", title = FIRST(SPLIT(d.content || "", '\\n'))
                              FILTER CONTAINS(name, "_10-K_") OR CONTAINS(title, " Form 10-K, ")   // only the 10-Ks
                              RETURN {{id: d._id, partition: d.partition_id, name, title}}"""):
    from_title = re.match(FILING_TITLE, doc["title"] or "")
    from_name = re.search(r"([A-Z]+)_10-K_(\d{4}-\d{2}-\d{2})_", doc["name"])
    company, ticker, end = from_title.groups() if from_title else (from_name[1], from_name[1], from_name[2])
    tenks[ticker] = (company, end, doc)
missing = sorted(set(CIKS) - set(tenks))
if missing:
    print(f"   ! no 10-K in {my.CDP_PROJECT_NAME}_Documents for {', '.join(missing)}: their figures can't be linked "
          "(check step 3: AutoGraph may have put those 10-Ks in a VectorRAG partition)")

for ticker, (company, end, doc) in sorted(tenks.items()):
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{CIKS[ticker]:010d}.json"
    request = urllib.request.Request(url, headers={"User-Agent": f"{my.SEC_USER_AGENT} {my.MY_EMAIL}"})  # SEC asks for a contact email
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

db.collection(FACTS).insert_many(facts, overwrite_mode="update", raise_on_document_error=True)  # "update": re-runs keep embeddings; raise: stop on any failed insert
db.collection(EDGES).insert_many(edges, overwrite_mode="update", raise_on_document_error=True)
print(f"   {len(facts)} facts in `{FACTS}`, each linked to its 10-K by `{EDGES}`")


# 2. Embed the facts with the project's model (AutoGraph endpoint: adds `text_embedding` + a vector index)
my.heading("2. Embed the facts (AutoGraph, with the same model as the rest of the graph)")
result = ai.communication.send_request("post", f"{project.autograph.service_path.rstrip('/')}/v1/embed-field-in-collection",
                                       data={"collection": FACTS, "field": "text"})
print(f"   {result.get('documentsUpdated', 0)} embedded, {result.get('documentsSkipped', 0)} already were")


# 3. Register the custom retriever: it's a document, so edit TOOL and re-run to change it
my.heading(f"3. Register the custom retriever `{TOOL_ID}` in the `Tools` collection")
if not db.has_collection("Tools"):
    db.create_collection("Tools")
db.collection("Tools").insert(TOOL, overwrite=True)


# 4. Ask each question both ways, side by side
for question in sys.argv[1:] or QUESTIONS:  # or ask your own: source _run.sh "Which company has the most cash?"
    print(f"\n\033[1mQ: {question}\033[0m")

    # Custom retriever: query_type 4 (CUSTOM) names the tool. Not in the SDK's ask() yet, so REST.
    custom = ai.communication.send_request("post", f"{retriever.service_path.rstrip('/')}/v1/graphrag-query", data={
        "query": question, "query_type": 4, "custom_tools": [TOOL_ID], "auto_select_partitions": False,  # search every partition (see README)
        "response_instructions": my.CDP_ANSWER_STYLE, "show_citations": False})
    print(f"\n\033[1m-- custom retriever ({TOOL_ID}):\033[0m\n{custom['result'].strip()}")

    # The step-4 way (unified), for comparison
    base = retriever.ask(question, query_type=QueryType.UNIFIED, response_instructions=my.CDP_ANSWER_STYLE, show_citations=False)
    print(f"\n\033[1m-- step 4 retriever (unified):\033[0m\n{base.result.strip()}")
