"""
Step 3: turn the corpus graph into a KNOWLEDGE GRAPH.

AutoGraph starts one importer job per partition (cluster). For a FullGraphRAG
partition the importer cuts each document into chunks, embeds them, has the LLM
extract entities and relationships from every chunk, then groups the entities
into communities and has the LLM write a summary of each one.

    python main.py            import (or check) the knowledge graph, then explore it
    python main.py explore    only explore it
    python main.py cancel     stop an import that is running on the platform

The import runs on the platform, not on your machine: stopping this script does
not stop it. Use `cancel` for that.
"""
import os
import sys
import time
from pathlib import Path

from arango import ArangoClient
from arango_ai_sdk import ArangoAIClient
from arango_ai_sdk.exceptions import AutoGraphBusyError, IngestionFailedError, ProjectNotFoundError
from dotenv import load_dotenv

# --- Settings (the same names are used in every step) ------------------------
DB_NAME = "sec_filings_py"
PROJECT_NAME = "SEC10K_py"
CATEGORY = "annual_reports"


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
def build_knowledge_graph(project, db):
    heading("Build the knowledge graph", "Orchestration starts one importer job (its own pod) per "
            "partition. The LLM reads every ~1,200-token chunk and writes Entities, RELATED_TO edges between "
            "them, and Communities with summaries. Partitions that are already up to date are skipped. "
            "For seven 10-Ks expect 30 to 50 minutes.")
    try:
        result = project.autograph.orchestrate(
            [CATEGORY], poll_interval=15,
            on_progress=progress(lambda s: f"{s.phase}: {s.completed_jobs}/{s.total_jobs} partitions done"),
        )
    except IngestionFailedError as exc:
        # Importer jobs retry on transient errors (an LLM rate limit, say). A run can end
        # "failed" even though every job then succeeded, so trust the per-partition results.
        result = exc.job_status
        jobs = getattr(result, "jobs", None) or []
        if not jobs or result.failed_jobs or not all(j.status == "completed" and j.imported for j in jobs):
            raise
        print(f"   ! the run reported '{result.status}', but all {len(jobs)} partitions imported")
    if result is None:
        print("   = the knowledge graph is already up to date")
    else:
        print(f"   + imported {sum(1 for j in result.jobs if j.imported)} partition(s)")


def explore(db):
    heading("Explore the knowledge graph", "All of it is ordinary ArangoDB collections. These are AQL queries.")
    p = PROJECT_NAME
    if not db.has_collection(f"{p}_Entities"):
        sys.exit("No knowledge graph yet. Run this step without arguments first.")

    def show(title, aql):
        print(f"\n   {title}")
        for row in db.aql.execute(aql):
            print(f"     {row}")

    print("\n   What got built (collection: documents)")
    for name in ("Documents", "Chunks", "Entities", "Communities", "Relations"):
        print(f"     {p}_{name:<12} {db.collection(f'{p}_{name}').count():>7,}")

    show("Edge types in the Relations collection (type: from -> to)", f"""
        FOR e IN {p}_Relations
          COLLECT type = e.type, f = PARSE_IDENTIFIER(e._from).collection,
                  t = PARSE_IDENTIFIER(e._to).collection WITH COUNT INTO n
          SORT n DESC
          RETURN CONCAT(type, ": ", f, " -> ", t, "  x", n)""")

    show("Entities by type (the ontology chosen in step 2)", f"""
        FOR e IN {p}_Entities
          COLLECT type = e.entity_type WITH COUNT INTO n
          SORT n DESC LIMIT 12
          RETURN CONCAT(type, ": ", n)""")

    show("Most connected entities (by RELATED_TO edges)", f"""
        FOR r IN {p}_Relations FILTER r.type == "RELATED_TO"
          FOR id IN [r._from, r._to]
            COLLECT entity = id WITH COUNT INTO degree
            SORT degree DESC LIMIT 8
            LET e = DOCUMENT(entity)
            RETURN CONCAT(e.entity_name, " (", e.entity_type, "): ", degree)""")

    show("NVIDIA's neighbours (RELATED_TO, either direction)", f"""
        FOR n IN {p}_Entities FILTER n.entity_name == "NVIDIA"
          FOR other, r IN 1 ANY n {p}_Relations FILTER r.type == "RELATED_TO"
            SORT r.weight DESC LIMIT 8
            RETURN r._from == n._id
              ? CONCAT("NVIDIA -[", r.relationship_type, "]-> ", other.entity_name)
              : CONCAT(other.entity_name, " -[", r.relationship_type, "]-> NVIDIA")""")

    show("Top-level community summaries (what GLOBAL search reads)", f"""
        FOR c IN {p}_Communities SORT c.level DESC, c.occurrence DESC LIMIT 5
          RETURN c.report_json.title""")

    print(f"\n   Explore it yourself: web UI -> database `{DB_NAME}` -> Graphs -> `{p}_kg`")


def cancel(ai, project):
    """Stop the import running on the platform. The SDK doesn't expose the run's ID, but
    asking for a second run is refused with a 409 whose details name the running one."""
    path = project.autograph.service_path.rstrip("/")
    try:
        ai.communication.send_request("post", f"{path}/v1/orchestrate",
                                      data={"project": PROJECT_NAME, "categories": [CATEGORY]})
        sys.exit("No import was running, and that request may have started one. Run `cancel` again.")
    except Exception as exc:  # the expected 409 "already in progress"
        run_id = next((w.strip("(),.:") for w in str(exc).split() if w.startswith("orch_")), None)
        if not run_id:
            raise
    answer = ai.communication.send_request("delete", f"{path}/v1/orchestrate/{run_id}")
    print(answer.get("message", answer))


def main():
    verify = load_settings()
    if not verify:
        import urllib3
        urllib3.disable_warnings()
    url, user, password = os.environ["ARANGO_URL"], os.environ["ARANGO_USERNAME"], os.environ["ARANGO_PASSWORD"]
    db = ArangoClient(hosts=url, verify_override=verify).db(DB_NAME, username=user, password=password)
    if sys.argv[1:] == ["explore"]:
        explore(db)
        return

    ai = ArangoAIClient(base_url=url, username=user, password=password, db_name=DB_NAME, verify=verify)
    try:
        project = ai.project.get(project_name=PROJECT_NAME)
    except ProjectNotFoundError:
        sys.exit("No project yet. Run step 2 first.")
    if not project.autograph.is_deployed:
        sys.exit("AutoGraph is not deployed. Run step 2 first.")
    if sys.argv[1:] == ["cancel"]:
        cancel(ai, project)
        return
    try:
        build_knowledge_graph(project, db)
    except AutoGraphBusyError:
        sys.exit("AutoGraph is busy with another job. Wait for it, or stop it with `python main.py cancel`.")
    explore(db)
    print("\nNext: step 4 deploys a retriever to answer questions.  cd ../4_base_retriever && source _run.sh")


if __name__ == "__main__":
    main()
