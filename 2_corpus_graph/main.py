"""
Step 2: build the CORPUS GRAPH, then review (and correct) it.

Uploads the 10-K Markdown files to the Arango AI Suite and has AutoGraph map
them: embed every document, link similar documents, group them into clusters,
and propose, per cluster, how to turn it into a knowledge graph. We then review
that proposal and correct it before step 3 spends money on it.

    python main.py            build (or check) everything, then print the review
    python main.py review     only print the review

Every operation first checks what already exists, so re-running is safe.
"""
import os
import sys
from pathlib import Path

from arango_ai_sdk.exceptions import ProjectNotFoundError

# The settings and helpers shared by every step are in demo_shared_tools.py,
# in the folder above this one.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from demo_shared_tools import (
    CATEGORY,
    CHAT_MODEL,
    DB_NAME,
    EMBEDDING_MODEL,
    FILINGS_DIR,
    PROJECT_NAME,
    SECRET_PROFILE_NAME,
    connect_ai,
    connect_db,
    find_secret_profile,
    heading,
    load_settings,
    progress,
)


# =============================================================================
# Settings for this step
# =============================================================================
#
# DB_NAME, PROJECT_NAME, the models etc. are shared by every step:
# see demo_shared_tools.py.

# The kinds of things the LLM should extract in step 3 (the "ontology").
#
# The strategizer proposes its own; for 10-Ks it picks accounting terms
# (INVENTORY, AUDIT_OPINION...), so we replace them with what people actually
# ask about.
#
# Set to None to keep the strategizer's proposal.
ENTITY_TYPES = ["COMPANY", "PERSON", "PRODUCT", ...]
ENTITY_TYPES = None
 


# =============================================================================
# The work, one function per stage
# =============================================================================

# -----------------------------------------------------------------------------
# 1. Database
# -----------------------------------------------------------------------------
def create_database(sys_db):
    heading(
        "Create the database",
        "A database holds collections, graphs and AI Suite projects. "
        "Only the `_system` database can create other databases.",
    )

    if sys_db.has_database(DB_NAME):
        print(f"   = database `{DB_NAME}` already exists")
    else:
        sys_db.create_database(DB_NAME)
        print(f"   + created database `{DB_NAME}`")


# -----------------------------------------------------------------------------
# 2. AI Suite project
# -----------------------------------------------------------------------------
def create_project(ai):
    heading(
        "Create the AI Suite project",
        "A project is the container for one knowledge base: its "
        f"files, services and collections. Every collection it creates starts with `{PROJECT_NAME}_`.",
    )

    try:
        # Reuse the project if it already exists ...
        project = ai.project.get(project_name=PROJECT_NAME)
        print(f"   = project `{PROJECT_NAME}` already exists")

    except ProjectNotFoundError:
        # ... otherwise create it.
        project = ai.project.create(
            project_name=PROJECT_NAME,
            project_type="autograph",
            description="10-K annual reports of the Magnificent 7, fiscal year 2025",
        )
        print(f"   + created project `{PROJECT_NAME}`")

    return project


# -----------------------------------------------------------------------------
# 3. OpenAI key, stored as a secret profile
# -----------------------------------------------------------------------------
def store_api_key(ai):
    heading(
        "Store the OpenAI key as a secret profile",
        "The AI services call OpenAI from inside the "
        "platform. The key is sent once, stored encrypted, and from then on referred to by an ID.",
    )

    # Already stored? Return its ID.
    profile = find_secret_profile(ai, SECRET_PROFILE_NAME)

    if profile:
        print(f"   = secret profile `{SECRET_PROFILE_NAME}` already exists")
        return profile["profileId"]

    # Otherwise send the key to the platform once.
    created = ai.secret_profile.create(
        name=SECRET_PROFILE_NAME,
        secret=os.environ["OPENAI_API_KEY"],
        provider="openai",
        description=f"OpenAI key for {PROJECT_NAME}",
    )
    print(f"   + created secret profile `{SECRET_PROFILE_NAME}`")

    return created.profile_id


# -----------------------------------------------------------------------------
# 4. Upload the 10-K files
# -----------------------------------------------------------------------------
def upload_filings(ai, project):
    heading(
        "Upload the filings to the File Manager",
        "Files are stored on the platform under a scope "
        f"[project, category] = [{PROJECT_NAME}, {CATEGORY}]. AutoGraph finds them by category.",
    )

    # The local files from step 1.
    files = sorted(FILINGS_DIR.glob("*.md"))

    if not files:
        sys.exit(f"No .md files in {FILINGS_DIR}. Run step 1 first.")

    # Only upload files the project doesn't have yet.
    # (Re-uploading the same name would store a new *version* of it.)
    already = set(project.refresh().project_files)
    todo = [f for f in files if f.name not in already]

    if not todo:
        print(f"   = all {len(files)} files are already uploaded")
        return

    # Upload, and stop on the first failure.
    for result in ai.files.upload_files(todo, scope=[PROJECT_NAME, CATEGORY]):
        if result.status != "ok":
            sys.exit(f"Upload failed for {result.name}: {result.detail}")

    print(f"   + uploaded {len(todo)} files: {', '.join(f.name for f in todo)}")


# -----------------------------------------------------------------------------
# 5. Deploy the AutoGraph service
# -----------------------------------------------------------------------------
def deploy_autograph(project, profile_id, username):
    heading(
        "Deploy the AutoGraph service",
        "AutoGraph runs as its own container (a Kubernetes pod) next "
        "to the database. It does the heavy lifting of steps 2 and 3. Deploying it sets the project's "
        "chat and embedding models, which every later step reuses.",
    )

    autograph = project.autograph
    project.refresh()

    if autograph.is_deployed:
        print(f"   = AutoGraph `{autograph.service_id}` is already deployed")

    else:
        result = autograph.deploy(
            # Which provider and stored key to use for each model.
            chat_api_provider="openai",
            embedding_api_provider="openai",
            chat_secret_profile_id=profile_id,
            embedding_secret_profile_id=profile_id,

            # Which models to use.
            chat_model=CHAT_MODEL,
            embedding_model=EMBEDDING_MODEL,

            # A database user AutoGraph uses to resume file parsing if its pod restarts.
            fps_recovery_username=username,
        )
        print(f"   + deployed `{result.service_info.service_id}` ({CHAT_MODEL} + {EMBEDDING_MODEL})")

    # Deployed or not, wait until the service actually responds.
    print("   . waiting for it to answer its health check (a new pod can take a few minutes) ...")

    if not autograph.wait_until_ready(timeout=600):
        sys.exit("AutoGraph is not ready after 10 minutes. Run this step again to keep waiting.")


# -----------------------------------------------------------------------------
# 6. Build the corpus graph
# -----------------------------------------------------------------------------
def build_corpus_graph(project, db):
    heading(
        "Build the corpus graph",
        "AutoGraph embeds each document (one vector per file), links each "
        "one to its most similar documents (SIMILAR_TO), and groups them into clusters (IN_DOMAIN).",
    )

    # Which files are already in the corpus graph?
    sources = f"{PROJECT_NAME}_sources"

    if db.has_collection(sources):
        built = set(db.aql.execute(f"FOR s IN {sources} RETURN s.filename"))
    else:
        built = set()

    # Which local files are not in it yet?
    missing = [f.name for f in FILINGS_DIR.glob("*.md") if f.name not in built]

    if not missing:
        print(f"   = the corpus graph already holds all {len(built)} files")
        return

    # Build it. incremental=True adds new files to an existing corpus
    # instead of rebuilding it from scratch.
    status = project.autograph.corpus_build(
        [CATEGORY],
        incremental=bool(built),
        poll_interval=10,
        on_progress=progress(lambda s: f"{s.status} {s.progress}%"),
    )
    print(f"   + corpus graph: {status.document_count} documents in {status.cluster_count} cluster(s)")


# -----------------------------------------------------------------------------
# 7. Choose (and correct) a strategy per cluster
# -----------------------------------------------------------------------------
def set_entity_types(ai, project, strategy):
    """
    Replace one cluster's proposed entity types with ENTITY_TYPES.

    The SDK has no call for this yet, so we use AutoGraph's REST endpoint
    through the SDK's connection.
    """
    path = f"{project.autograph.service_path.rstrip('/')}/v1/rag-strategizer/strategy/{strategy.cluster_id}"

    ai.communication.send_request(
        "patch",
        path,
        data={
            "strategy_type": strategy.strategy_type,
            "entity_types": ENTITY_TYPES,
        },
    )


def choose_strategies(ai, project, db):
    heading(
        "Choose a strategy per cluster, then correct it",
        "The strategizer reads each cluster and "
        "proposes FullGraphRAG (extract a knowledge graph) or VectorRAG (vectors only), plus the entity "
        "types worth extracting. It is only a proposal, stored in the database, and we can edit it.",
    )

    autograph = project.autograph

    # Do we already have one strategy per cluster?
    clusters = db.collection(f"{PROJECT_NAME}_domains").count()
    stored = autograph.strategies()

    if stored.total_strategies >= clusters:
        print(f"   = {stored.total_strategies} strategies already stored for {clusters} cluster(s)")

    else:
        # No: ask the strategizer to propose them, then read them back.
        autograph.strategize(
            [CATEGORY],
            poll_interval=10,
            on_progress=progress(lambda s: f"{s.status} {s.clusters_done}/{s.clusters_total} clusters"),
        )
        stored = autograph.strategies()

    # Replace the proposed entity types with ours, where they differ.
    for s in stored.strategies:
        wants_graph = s.strategy_type == "FullGraphRAG"
        differs = list(s.entity_types) != ENTITY_TYPES

        if ENTITY_TYPES and wants_graph and differs:
            print(f"   ! the strategizer proposed: {', '.join(s.entity_types)}")

            set_entity_types(ai, project, s)
            print("   + replaced them with ours (ENTITY_TYPES at the top of main.py)")


# -----------------------------------------------------------------------------
# 8. Review what was built
# -----------------------------------------------------------------------------
def review(db):
    heading(
        "Review the corpus graph",
        "Everything above is ordinary ArangoDB data. These are AQL queries.",
    )

    p = PROJECT_NAME

    # Each document and the cluster it was put in.
    print("\n   Documents (sources) and their cluster (domain):")

    for row in db.aql.execute(f"""
            FOR s IN {p}_sources
              FOR d IN 1 OUTBOUND s {p}_corpus_relations
                SORT s.filename
                RETURN CONCAT("     ", s.filename, "  ->  ", d._key, "  (", LENGTH(s.embeddings), "-dim embedding)")"""):
        print(row)

    # The five most similar document pairs.
    print("\n   Most similar pairs (SIMILAR_TO, by fused rank score):")

    for row in db.aql.execute(f"""
            FOR e IN {p}_similarities SORT e.rrf_score DESC LIMIT 5
              RETURN CONCAT("     ", DOCUMENT(e._from).filename, " ~ ", DOCUMENT(e._to).filename,
                            "  semantic rank ", e.semantic_rank, ", lexical rank ", e.lexical_rank)"""):
        print(row)

    # The strategy chosen for each cluster.
    print("\n   Strategy per cluster (rags):")

    for row in db.aql.execute(f"""
            FOR r IN {p}_rags
              RETURN CONCAT("     ", r.rag_partition_id, ": ", r.strategy_type, ", ", r.document_count,
                            " docs\\n       entity types: ", CONCAT_SEPARATOR(", ", r.entity_types))"""):
        print(row)

    print(f"\n   Explore it yourself: web UI -> database `{DB_NAME}` -> Graphs -> `{p}_CorpusGraph`")


# =============================================================================
# Main
# =============================================================================

def main():
    # --- Load settings ---------------------------------------------------------
    # This step also needs the OpenAI key: it stores it on the platform.
    verify = load_settings("OPENAI_API_KEY")

    # `python main.py review`: only print the review, then stop.
    if sys.argv[1:] == ["review"]:
        review(connect_db(verify))
        return

    # --- Build everything, step by step ----------------------------------------
    # Only the `_system` database can create other databases.
    create_database(connect_db(verify, "_system"))
    db = connect_db(verify)

    # The AI Suite client signs in once and is bound to our database.
    ai = connect_ai(verify)

    project = create_project(ai)
    profile_id = store_api_key(ai)

    upload_filings(ai, project)
    deploy_autograph(project, profile_id, os.environ["ARANGO_USERNAME"])

    build_corpus_graph(project, db)
    choose_strategies(ai, project, db)

    review(db)

    print("\nNext: step 3 turns this into a knowledge graph.  cd ../3_knowledge_graph && source _run.sh")


if __name__ == "__main__":
    main()
