"""
Step 2: build the CORPUS GRAPH, then review it.

Uploads the 10-K Markdown files to the Arango AI Suite and has AutoGraph map them:
embed every document, link similar documents, group them into clusters, and propose,
per cluster, how to turn it into a knowledge graph (the "strategy").

    python main.py            build everything (skips what already exists), then print the review
    python main.py review     only print the review
"""
import os, sys, fupi
from arango_ai_sdk.exceptions import ProjectNotFoundError
from demo_shared_tools import *  # DB_NAME, PROJECT_NAME, CATEGORY, models, connect_db/ai, heading, progress ...

ENTITY_TYPES = None  # e.g. ["COMPANY", "PERSON", "PRODUCT", ...] to replace the strategizer's proposed ontology
P = PROJECT_NAME     # prefix of every collection AutoGraph creates


def review(db):
    heading("Review the corpus graph", "Everything AutoGraph built is ordinary ArangoDB data. These are AQL queries.")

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

    print(f"\n   Explore it yourself: web UI -> database `{DB_NAME}` -> Graphs -> `{P}_CorpusGraph`")


if sys.argv[1:] == ["review"]:
    review(connect_db())
    sys.exit()


# 1. Database (only `_system` can create databases)
heading("Create the database", "A database holds collections, graphs and AI Suite projects.")
sys_db = connect_db("_system")
if not sys_db.has_database(DB_NAME):
    sys_db.create_database(DB_NAME)
db = connect_db()
ai = connect_ai()  # AI Suite client, bound to our database


# 2. AI Suite project: the container for one knowledge base (its files, services and collections)
heading("Create the AI Suite project", f"Every collection it creates starts with `{P}_`.")
try:
    project = ai.project.get(project_name=PROJECT_NAME)  # reuse it if it exists ...
except ProjectNotFoundError:
    project = ai.project.create(project_name=PROJECT_NAME, project_type="autograph",  # ... else create it
                                description="10-K annual reports of the Magnificent 7, fiscal year 2025")


# 3. Store the OpenAI key on the platform once; from then on it's referred to by an ID
heading("Store the OpenAI key as a secret profile", "The AI services call OpenAI from inside the platform.")
profile = find_secret_profile(ai)
if profile:
    profile_id = profile["profileId"]
else:
    profile_id = ai.secret_profile.create(name=SECRET_PROFILE_NAME, secret=os.environ["OPENAI_API_KEY"],
                                          provider="openai", description=f"OpenAI key for {PROJECT_NAME}").profile_id


# 4. Upload the 10-K files to the File Manager, under scope [project, category]
heading("Upload the filings", f"Scope [{PROJECT_NAME}, {CATEGORY}]. AutoGraph finds them by category.")
already = set(project.refresh().project_files)
todo = [f for f in sorted(FILINGS_DIR.glob("*.md")) if f.name not in already]  # re-uploading would add a new version
if todo:
    ai.files.upload_files(todo, scope=[PROJECT_NAME, CATEGORY])
print(f"   {len(todo)} uploaded, {len(already)} already there")


# 5. Deploy AutoGraph: its own container next to the database; sets the project's chat + embedding models
heading("Deploy the AutoGraph service", "Waits for the pod to answer (a new one can take a few minutes).")
if not project.autograph.is_deployed:
    project.autograph.deploy(
        chat_api_provider="openai", chat_model=CHAT_MODEL, chat_secret_profile_id=profile_id,
        embedding_api_provider="openai", embedding_model=EMBEDDING_MODEL, embedding_secret_profile_id=profile_id,
        fps_recovery_username=os.environ["ARANGO_USERNAME"],  # lets file parsing resume if the pod restarts
    )
project.autograph.wait_until_ready(timeout=600)


# 6. Build the corpus graph: one vector per file, SIMILAR_TO edges, clusters (IN_DOMAIN)
heading("Build the corpus graph", "Embed each document, link similar ones, group them into clusters.")
built = set(db.aql.execute(f"FOR s IN {P}_sources RETURN s.filename")) if db.has_collection(f"{P}_sources") else set()
if any(f.name not in built for f in FILINGS_DIR.glob("*.md")):
    status = project.autograph.corpus_build(
        [CATEGORY], incremental=bool(built),  # incremental: add new files instead of rebuilding
        poll_interval=10, on_progress=progress(lambda s: f"{s.status} {s.progress}%"))
    print(f"   {status.document_count} documents in {status.cluster_count} cluster(s)")


# 7. Strategy per cluster: FullGraphRAG (extract a knowledge graph) or VectorRAG, plus entity types.
#    It's only a proposal stored in the database, so we can correct it before step 3 spends money.
heading("Choose a strategy per cluster", "The strategizer proposes; we may override the entity types.")
if project.autograph.strategies().total_strategies < db.collection(f"{P}_domains").count():
    project.autograph.strategize([CATEGORY], poll_interval=10,
                                 on_progress=progress(lambda s: f"{s.status} {s.clusters_done}/{s.clusters_total} clusters"))

for s in project.autograph.strategies().strategies:
    if ENTITY_TYPES and s.strategy_type == "FullGraphRAG":  # no SDK call to edit a strategy yet: REST
        print(f"   proposed: {', '.join(s.entity_types)}  -> replacing with ENTITY_TYPES")
        ai.communication.send_request("patch", f"{project.autograph.service_path.rstrip('/')}/v1/rag-strategizer/strategy/{s.cluster_id}",
                                      data={"strategy_type": s.strategy_type, "entity_types": ENTITY_TYPES})


review(db)
print("\nNext: step 3 turns this into a knowledge graph.  cd ../3_knowledge_graph && source _run.sh")
