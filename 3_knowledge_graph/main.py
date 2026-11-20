"""
Step 3: turn the corpus graph into a KNOWLEDGE GRAPH.

AutoGraph starts one importer job per partition (cluster). For a FullGraphRAG partition
it cuts each document into chunks, embeds them, has the LLM extract entities and
relationships from every chunk, then groups the entities into communities and has
the LLM summarize each one. For the 2025 filings (~850K tokens) expect about an hour.

It builds the knowledge graph (skipping partitions already done), then explores it with AQL.
"""
import fupi
from arango_ai_sdk.exceptions import IngestionFailedError
from arango import ArangoClient
from arango_ai_sdk import ArangoAIClient
import setup as my  # demo settings, and your settings from .env

P = my.CDP_PROJECT_NAME  # prefix of every collection AutoGraph creates
ai = ArangoAIClient(my.ARANGO_URL, my.ARANGO_USERNAME, my.ARANGO_PASSWORD, my.ARANGO_DB_NAME, verify=my.VERIFY_TLS)
project = ai.project.get(project_name=my.CDP_PROJECT_NAME)

def show(title, aql):
    """Print a title, then one line per row of an AQL query."""
    print(f"\n   {title}")
    for row in db.aql.execute(aql):
        print(f"     {row}")



# 1. Build the knowledge graph (runs on the platform: stopping this script doesn't stop it)
my.heading("Build the knowledge graph", "One importer job (its own pod) per partition. The LLM reads every "
        "~1,200-token chunk and writes Entities, RELATED_TO edges, and Communities with summaries.")

try:
    project.autograph.orchestrate([my.CDP_CATEGORY], poll_interval=15,
        on_progress=my.progress(lambda s: f"{s.phase}: {s.completed_jobs}/{s.total_jobs} partitions done"))
except IngestionFailedError as e:  # jobs retry on LLM rate limits: a run can end "failed" yet every partition imported
    print(f"   ! run reported '{e.job_status.status}': check the counts below")



# 2. Reporting: all of it is ordinary ArangoDB collections, queried with AQL
my.heading("Explore the knowledge graph", "All of it is ordinary ArangoDB collections. These are AQL queries.")

db = ArangoClient(hosts=my.ARANGO_URL, verify_override=my.VERIFY_TLS).db(my.ARANGO_DB_NAME, username=my.ARANGO_USERNAME, password=my.ARANGO_PASSWORD)
print("\n   What got built (collection: documents)")
for name in ("Documents", "Chunks", "Entities", "Communities", "Relations"):
    print(f"     {P}_{name:<12} {db.collection(f'{P}_{name}').count():>7,}")

show("Edge types in the Relations collection (type: from -> to)", f"""
    FOR e IN {P}_Relations
      COLLECT type = e.type, f = PARSE_IDENTIFIER(e._from).collection,
              t = PARSE_IDENTIFIER(e._to).collection WITH COUNT INTO n
      SORT n DESC
      RETURN CONCAT(type, ": ", f, " -> ", t, "  x", n)""")

show("Entities by type (the ontology chosen in step 2)", f"""
    FOR e IN {P}_Entities
      COLLECT type = e.entity_type WITH COUNT INTO n
      SORT n DESC LIMIT 12
      RETURN CONCAT(type, ": ", n)""")

show("Most connected entities (by RELATED_TO edges)", f"""
    FOR r IN {P}_Relations FILTER r.type == "RELATED_TO"
      FOR id IN [r._from, r._to]
        COLLECT entity = id WITH COUNT INTO degree
        SORT degree DESC LIMIT 8
        LET e = DOCUMENT(entity)
        RETURN CONCAT(e.entity_name, " (", e.entity_type, "): ", degree)""")

show("NVIDIA's neighbours (a one-hop graph traversal, either direction)", f"""
    FOR n IN {P}_Entities FILTER n.entity_name == "NVIDIA"
      FOR other, r IN 1 ANY n {P}_Relations FILTER r.type == "RELATED_TO"
        SORT r.weight DESC LIMIT 8
        RETURN r._from == n._id
          ? CONCAT("NVIDIA -[", r.relationship_type, "]-> ", other.entity_name)
          : CONCAT(other.entity_name, " -[", r.relationship_type, "]-> NVIDIA")""")

show("Top-level community summaries (what GLOBAL search reads)", f"""
    FOR c IN {P}_Communities SORT c.level DESC, c.occurrence DESC LIMIT 5
      RETURN c.report_json.title""")

print(f"\n   Explore it yourself: web UI -> database `{my.ARANGO_DB_NAME}` -> Graphs -> `{P}_kg`")
print("\nNext: step 4 deploys a retriever to answer questions.  cd ../4_base_retriever && source _run.sh")
