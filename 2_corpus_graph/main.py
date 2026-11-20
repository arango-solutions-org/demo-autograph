"""
Step 2: build the CORPUS GRAPH, then review it. Re-running it adds to what's built, and asks the strategizer for a new plan.

Uploads the filings' Markdown files to the Arango AI Suite and has AutoGraph map them:
embed every document, link similar documents, group them into clusters, and propose,
per cluster, how to turn it into a knowledge graph (the "strategy").
"""
import fupi
from arango import ArangoClient
from arango_ai_sdk import ArangoAIClient
from arango_ai_sdk.exceptions import ProjectNotFoundError
import setup as my  # demo settings, and your settings from .env

ENTITY_TYPES = None  # e.g. ["COMPANY", "PERSON", "PRODUCT", ...] to replace the strategizer's proposed ontology
P = my.CDP_PROJECT_NAME     # prefix of every collection AutoGraph creates



# 1. Database (only `_system` can create databases)
my.heading("Create the database", "A database holds collections, graphs and AI Suite projects.")

client = ArangoClient(hosts=my.ARANGO_URL, verify_override=my.VERIFY_TLS)
sys_db = client.db("_system", username=my.ARANGO_USERNAME, password=my.ARANGO_PASSWORD)
if not sys_db.has_database(my.ARANGO_DB_NAME): sys_db.create_database(my.ARANGO_DB_NAME)
db = client.db(my.ARANGO_DB_NAME, username=my.ARANGO_USERNAME, password=my.ARANGO_PASSWORD)
ai = ArangoAIClient(my.ARANGO_URL, my.ARANGO_USERNAME, my.ARANGO_PASSWORD, my.ARANGO_DB_NAME, verify=my.VERIFY_TLS)  # AI Suite client, bound to our database



# 2. AI Suite project: the container for one knowledge base (its files, services and collections)
my.heading("Create the AI Suite project", f"Every collection it creates starts with `{P}_`.")

try:
    project = ai.project.get(project_name=my.CDP_PROJECT_NAME)   # reuse it if it exists ...
except ProjectNotFoundError:
    project = ai.project.create(project_name=my.CDP_PROJECT_NAME, project_type="autograph",  # ... else create it
                                description="SEC filings of the Magnificent 7, 2025")



# 3. Store the OpenAI key on the platform once; from then on it's referred to by an ID
my.heading("Store the OpenAI key as a secret profile", "The AI services call OpenAI from inside the platform.")

profiles = ai.communication.send_request("get", "/_platform/acp/v1/secrets")["profiles"]  # no SDK call to list them yet: REST
profile = next((p for p in profiles if p["name"] == my.CDP_SECRET_NAME), None)
if profile:
    profile_id = profile["profileId"]
else:
    profile_id = ai.secret_profile.create(name=my.CDP_SECRET_NAME, secret=my.OPENAI_API_KEY,
                                          provider="openai", description=f"OpenAI key for {my.CDP_PROJECT_NAME}").profile_id



# 4. Upload every file to the File Manager, under scope [project, category] (an existing name gets a new version)
my.heading("Upload the filings", f"Scope [{my.CDP_PROJECT_NAME}, {my.CDP_CATEGORY}]. AutoGraph finds them by category.")

files = sorted(my.FILINGS_DIR.glob("*.md"))
for i in range(0, len(files), 100):                                      # one request carries at most 100 files
    ai.files.upload_files(files[i:i + 100], scope=[my.CDP_PROJECT_NAME, my.CDP_CATEGORY])



# 5. Deploy an AutoGraph container next to the database
my.heading("Deploy the AutoGraph service", "Waits for the pod to answer (a new one can take a few minutes).")

if not project.autograph.is_deployed:
    project.autograph.deploy(
        chat_api_provider="openai", 
        chat_model=my.CDP_CHAT_MODEL, 
        chat_secret_profile_id=profile_id,
        embedding_api_provider="openai", 
        embedding_model=my.CDP_EMBEDDING_MODEL, 
        embedding_secret_profile_id=profile_id,
        fps_recovery_username=my.ARANGO_USERNAME,  
    )
project.autograph.wait_until_ready(timeout=600)



# 6. Build the corpus graph: one vector per file, SIMILAR_TO edges, clusters (IN_DOMAIN)
my.heading("Build the corpus graph", "Embed each document, link similar ones, group them into clusters.")

status = project.autograph.corpus_build(
    [my.CDP_CATEGORY], 
    incremental=db.has_collection(f"{P}_sources"), 
    poll_interval=10, 
    on_progress=my.progress(lambda s: f"{s.status} {s.progress}%"))

print(f"   {status.document_count} documents in {status.cluster_count} cluster(s): "
      f"{status.documents_added} added, {status.documents_removed} removed, {status.documents_unchanged} unchanged")



# 7. Strategy per cluster: FullGraphRAG (extract a knowledge graph) or VectorRAG, plus entity types.
#    It's only a proposal stored in the database, so we can correct it before step 3 spends money.
my.heading("Choose a strategy per cluster", "The strategizer proposes; we may override the entity types.")

project.autograph.strategize([my.CDP_CATEGORY], 
                             poll_interval=10,
                             on_progress=my.progress(lambda s: f"{s.status} {s.clusters_done}/{s.clusters_total} clusters"))

for s in project.autograph.strategies().strategies:
    if ENTITY_TYPES and s.strategy_type == "FullGraphRAG":  # no SDK call to edit a strategy yet: REST
        ai.communication.send_request("patch", f"{project.autograph.service_path.rstrip('/')}/v1/rag-strategizer/strategy/{s.cluster_id}",
                                      data={"strategy_type": s.strategy_type, "entity_types": ENTITY_TYPES})



# 8. Review: everything AutoGraph built is ordinary ArangoDB data, queried with AQL
my.heading("Review the corpus graph", "Everything AutoGraph built is ordinary ArangoDB data. These are AQL queries.")

print("\n   Documents (sources) and their cluster (domain):")
for row in db.aql.execute(f"""
    FOR s IN {P}_sources
      FOR d IN 1 OUTBOUND s {P}_corpus_relations
        SORT s.filename
        RETURN CONCAT("     ", s.filename, "  ->  ", d._key, "  (", LENGTH(s.embeddings), "-dim embedding)")"""):
    print(row)

print("\n   Most similar pairs (SIMILAR_TO, by fused rank score):")
for row in db.aql.execute(f"""
    FOR e IN {P}_similarities SORT e.rrf_score DESC LIMIT 5
      RETURN CONCAT("     ", DOCUMENT(e._from).filename, " ~ ", DOCUMENT(e._to).filename,
                    "  semantic rank ", e.semantic_rank, ", lexical rank ", e.lexical_rank)"""):
    print(row)

print("\n   Strategy per cluster (rags):")
for row in db.aql.execute(f"""
    FOR r IN {P}_rags
      RETURN CONCAT("     ", r.rag_partition_id, ": ", r.strategy_type, ", ", r.document_count,
                    " docs\\n       entity types: ", CONCAT_SEPARATOR(", ", r.entity_types))"""):
    print(row)

print(f"\n   Explore it yourself: web UI -> database `{my.ARANGO_DB_NAME}` -> Graphs -> `{P}_CorpusGraph`")
print("\nNext: step 3 turns this into a knowledge graph.  cd ../3_knowledge_graph && source _run.sh")
