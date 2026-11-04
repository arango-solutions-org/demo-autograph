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
import time
from pathlib import Path

from arango import ArangoClient
from arango_ai_sdk import ArangoAIClient
from arango_ai_sdk.exceptions import ProjectNotFoundError
from dotenv import load_dotenv

# --- Settings (the same names are used in every step) ------------------------
DB_NAME = "sec_filings_py"          # the ArangoDB database everything lives in
PROJECT_NAME = "SEC10K_py"          # the AI Suite project; prefix of every collection
CATEGORY = "annual_reports"         # a label grouping uploaded files inside the project
SECRET_PROFILE_NAME = f"{PROJECT_NAME}-openai"
CHAT_MODEL = "gpt-5.4-mini"                 # reads text, writes summaries and answers
EMBEDDING_MODEL = "text-embedding-3-small"  # turns text into vectors for similarity search

FILINGS_DIR = Path(__file__).resolve().parent.parent / "data" / "10k_markdown"  # from step 1

# The kinds of things the LLM should extract in step 3 (the "ontology"). The
# strategizer proposes its own; for 10-Ks it picks accounting terms (INVENTORY,
# AUDIT_OPINION...), so we replace them with what people actually ask about.
# Set to None to keep the strategizer's proposal.
ENTITY_TYPES = [
    "COMPANY", "PERSON", "PRODUCT", "TECHNOLOGY", "BUSINESS_SEGMENT", "MARKET",
    "RISK_FACTOR", "REGULATION", "LEGAL_PROCEEDING", "LOCATION", "FINANCIAL_METRIC",
    "STRATEGIC_INITIATIVE",
]


# --- Connect -------------------------------------------------------------------
def load_settings():
    """Read credentials from the nearest .env file (this folder or any folder above)."""
    here = Path(__file__).resolve().parent
    for folder in (here, *here.parents):
        if (folder / ".env").is_file():
            load_dotenv(folder / ".env")  # variables already set in the shell win
            break
    needed = ("ARANGO_URL", "ARANGO_USERNAME", "ARANGO_PASSWORD", "OPENAI_API_KEY")
    missing = [key for key in needed if not os.environ.get(key)]
    if missing:
        sys.exit(f"Missing settings: {', '.join(missing)}. Put them in a .env file (see the main README).")
    # A local install (step 0) uses a self-signed certificate: set ARANGO_VERIFY_TLS=false.
    return os.environ.get("ARANGO_VERIFY_TLS", "true").lower() != "false"


def find_secret_profile(ai, name):
    """Look a secret profile up by name. The SDK can't list profiles yet, so we call
    the control plane's REST endpoint through the SDK's signed-in connection."""
    offset = 0
    while True:
        page = ai.communication.send_request("get", "/_platform/acp/v1/secrets", params={"offset": str(offset)})
        for profile in page.get("profiles", []):
            if profile.get("name") == name:
                return profile
        if not page.get("hasMore") or not page.get("profiles"):
            return None
        offset += len(page["profiles"])


def progress(describe):
    """An on_progress callback for a long platform job. The SDK calls it on every poll;
    print only when the status changes, plus a heartbeat every 5 minutes."""
    started, last = time.monotonic(), {"line": None, "minute": 0}

    def show(status):
        line, minute = describe(status), int((time.monotonic() - started) // 60)
        if line != last["line"] or minute >= last["minute"] + 5:
            print(f"   . {line}  ({minute} min)", flush=True)
            last.update(line=line, minute=minute)
    return show


def heading(title, why):
    print(f"\n\033[1;36m== {title}\033[0m\n   {why}")


# --- The work ------------------------------------------------------------------
def create_database(sys_db):
    heading("Create the database", "A database holds collections, graphs and AI Suite projects. "
            "Only the `_system` database can create other databases.")
    if sys_db.has_database(DB_NAME):
        print(f"   = database `{DB_NAME}` already exists")
    else:
        sys_db.create_database(DB_NAME)
        print(f"   + created database `{DB_NAME}`")


def create_project(ai):
    heading("Create the AI Suite project", "A project is the container for one knowledge base: its "
            f"files, services and collections. Every collection it creates starts with `{PROJECT_NAME}_`.")
    try:
        project = ai.project.get(project_name=PROJECT_NAME)
        print(f"   = project `{PROJECT_NAME}` already exists")
    except ProjectNotFoundError:
        project = ai.project.create(project_name=PROJECT_NAME, project_type="autograph",
                                    description="10-K annual reports of the Magnificent 7, fiscal year 2025")
        print(f"   + created project `{PROJECT_NAME}`")
    return project


def store_api_key(ai):
    heading("Store the OpenAI key as a secret profile", "The AI services call OpenAI from inside the "
            "platform. The key is sent once, stored encrypted, and from then on referred to by an ID.")
    profile = find_secret_profile(ai, SECRET_PROFILE_NAME)
    if profile:
        print(f"   = secret profile `{SECRET_PROFILE_NAME}` already exists")
        return profile["profileId"]
    created = ai.secret_profile.create(name=SECRET_PROFILE_NAME, secret=os.environ["OPENAI_API_KEY"],
                                       provider="openai", description=f"OpenAI key for {PROJECT_NAME}")
    print(f"   + created secret profile `{SECRET_PROFILE_NAME}`")
    return created.profile_id


def upload_filings(ai, project):
    heading("Upload the filings to the File Manager", "Files are stored on the platform under a scope "
            f"[project, category] = [{PROJECT_NAME}, {CATEGORY}]. AutoGraph finds them by category.")
    files = sorted(FILINGS_DIR.glob("*.md"))
    if not files:
        sys.exit(f"No .md files in {FILINGS_DIR}. Run step 1 first.")
    already = set(project.refresh().project_files)
    todo = [f for f in files if f.name not in already]  # re-uploading a name stores a new *version*
    if not todo:
        print(f"   = all {len(files)} files are already uploaded")
        return
    for result in ai.files.upload_files(todo, scope=[PROJECT_NAME, CATEGORY]):
        if result.status != "ok":
            sys.exit(f"Upload failed for {result.name}: {result.detail}")
    print(f"   + uploaded {len(todo)} files: {', '.join(f.name for f in todo)}")


def deploy_autograph(project, profile_id, username):
    heading("Deploy the AutoGraph service", "AutoGraph runs as its own container (a Kubernetes pod) next "
            "to the database. It does the heavy lifting of steps 2 and 3. Deploying it sets the project's "
            "chat and embedding models, which every later step reuses.")
    autograph = project.autograph
    project.refresh()
    if autograph.is_deployed:
        print(f"   = AutoGraph `{autograph.service_id}` is already deployed")
    else:
        result = autograph.deploy(
            chat_api_provider="openai", embedding_api_provider="openai",
            chat_secret_profile_id=profile_id, embedding_secret_profile_id=profile_id,
            chat_model=CHAT_MODEL, embedding_model=EMBEDDING_MODEL,
            # A database user AutoGraph uses to resume file parsing if its pod restarts.
            fps_recovery_username=username,
        )
        print(f"   + deployed `{result.service_info.service_id}` ({CHAT_MODEL} + {EMBEDDING_MODEL})")
    print("   . waiting for it to answer its health check (a new pod can take a few minutes) ...")
    if not autograph.wait_until_ready(timeout=600):
        sys.exit("AutoGraph is not ready after 10 minutes. Run this step again to keep waiting.")


def build_corpus_graph(project, db):
    heading("Build the corpus graph", "AutoGraph embeds each document (one vector per file), links each "
            "one to its most similar documents (SIMILAR_TO), and groups them into clusters (IN_DOMAIN).")
    sources = f"{PROJECT_NAME}_sources"
    built = set(db.aql.execute(f"FOR s IN {sources} RETURN s.filename")) if db.has_collection(sources) else set()
    missing = [f.name for f in FILINGS_DIR.glob("*.md") if f.name not in built]
    if not missing:
        print(f"   = the corpus graph already holds all {len(built)} files")
        return
    # incremental=True adds new files to an existing corpus instead of rebuilding it.
    status = project.autograph.corpus_build([CATEGORY], incremental=bool(built), poll_interval=10,
                                            on_progress=progress(lambda s: f"{s.status} {s.progress}%"))
    print(f"   + corpus graph: {status.document_count} documents in {status.cluster_count} cluster(s)")


def set_entity_types(ai, project, strategy):
    """Replace one cluster's proposed entity types with ENTITY_TYPES. The SDK has no
    call for this yet, so we use AutoGraph's REST endpoint through the SDK's connection."""
    path = f"{project.autograph.service_path.rstrip('/')}/v1/rag-strategizer/strategy/{strategy.cluster_id}"
    ai.communication.send_request("patch", path, data={"strategy_type": strategy.strategy_type,
                                                       "entity_types": ENTITY_TYPES})


def choose_strategies(ai, project, db):
    heading("Choose a strategy per cluster, then correct it", "The strategizer reads each cluster and "
            "proposes FullGraphRAG (extract a knowledge graph) or VectorRAG (vectors only), plus the entity "
            "types worth extracting. It is only a proposal, stored in the database, and we can edit it.")
    autograph = project.autograph
    clusters = db.collection(f"{PROJECT_NAME}_domains").count()
    stored = autograph.strategies()
    if stored.total_strategies >= clusters:
        print(f"   = {stored.total_strategies} strategies already stored for {clusters} cluster(s)")
    else:
        autograph.strategize([CATEGORY], poll_interval=10,
                             on_progress=progress(lambda s: f"{s.status} {s.clusters_done}/{s.clusters_total} clusters"))
        stored = autograph.strategies()
    for s in stored.strategies:
        if ENTITY_TYPES and s.strategy_type == "FullGraphRAG" and list(s.entity_types) != ENTITY_TYPES:
            print(f"   ! the strategizer proposed: {', '.join(s.entity_types)}")
            set_entity_types(ai, project, s)
            print("   + replaced them with ours (ENTITY_TYPES at the top of main.py)")


def review(db):
    heading("Review the corpus graph", "Everything above is ordinary ArangoDB data. These are AQL queries.")
    p = PROJECT_NAME
    print("\n   Documents (sources) and their cluster (domain):")
    for row in db.aql.execute(f"""
            FOR s IN {p}_sources
              FOR d IN 1 OUTBOUND s {p}_corpus_relations
                SORT s.filename
                RETURN CONCAT("     ", s.filename, "  ->  ", d._key, "  (", LENGTH(s.embeddings), "-dim embedding)")"""):
        print(row)
    print("\n   Most similar pairs (SIMILAR_TO, by fused rank score):")
    for row in db.aql.execute(f"""
            FOR e IN {p}_similarities SORT e.rrf_score DESC LIMIT 5
              RETURN CONCAT("     ", DOCUMENT(e._from).filename, " ~ ", DOCUMENT(e._to).filename,
                            "  semantic rank ", e.semantic_rank, ", lexical rank ", e.lexical_rank)"""):
        print(row)
    print("\n   Strategy per cluster (rags):")
    for row in db.aql.execute(f"""
            FOR r IN {p}_rags
              RETURN CONCAT("     ", r.rag_partition_id, ": ", r.strategy_type, ", ", r.document_count,
                            " docs\\n       entity types: ", CONCAT_SEPARATOR(", ", r.entity_types))"""):
        print(row)
    print(f"\n   Explore it yourself: web UI -> database `{DB_NAME}` -> Graphs -> `{p}_CorpusGraph`")


def main():
    verify = load_settings()
    if not verify:
        import urllib3
        urllib3.disable_warnings()
    url, user, password = os.environ["ARANGO_URL"], os.environ["ARANGO_USERNAME"], os.environ["ARANGO_PASSWORD"]
    client = ArangoClient(hosts=url, verify_override=verify)
    if sys.argv[1:] == ["review"]:
        review(client.db(DB_NAME, username=user, password=password))
        return

    create_database(client.db("_system", username=user, password=password))
    db = client.db(DB_NAME, username=user, password=password)
    # The AI Suite client signs in once and is bound to our database.
    ai = ArangoAIClient(base_url=url, username=user, password=password, db_name=DB_NAME, verify=verify)
    project = create_project(ai)
    profile_id = store_api_key(ai)
    upload_filings(ai, project)
    deploy_autograph(project, profile_id, user)
    build_corpus_graph(project, db)
    choose_strategies(ai, project, db)
    review(db)
    print("\nNext: step 3 turns this into a knowledge graph.  cd ../3_knowledge_graph && source _run.sh")


if __name__ == "__main__":
    main()
