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
import sys
from pathlib import Path

from arango_ai_sdk.exceptions import AutoGraphBusyError, IngestionFailedError

# The settings and helpers shared by every step are in demo_shared_tools.py,
# in the folder above this one.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from demo_shared_tools import (
    CATEGORY,
    DB_NAME,
    PROJECT_NAME,
    connect_ai,
    connect_db,
    get_project,
    heading,
    load_settings,
    progress,
)


# =============================================================================
# The work, one function per stage
# =============================================================================

# -----------------------------------------------------------------------------
# 1. Build the knowledge graph
# -----------------------------------------------------------------------------
def build_knowledge_graph(project, db):
    heading(
        "Build the knowledge graph",
        "Orchestration starts one importer job (its own pod) per "
        "partition. The LLM reads every ~1,200-token chunk and writes Entities, RELATED_TO edges between "
        "them, and Communities with summaries. Partitions that are already up to date are skipped. "
        "For seven 10-Ks expect 30 to 50 minutes.",
    )

    try:
        # Run the importer jobs and wait for them to finish.
        result = project.autograph.orchestrate(
            [CATEGORY],
            poll_interval=15,
            on_progress=progress(lambda s: f"{s.phase}: {s.completed_jobs}/{s.total_jobs} partitions done"),
        )

    except IngestionFailedError as exc:
        # Importer jobs retry on transient errors (an LLM rate limit, say). A run
        # can end "failed" even though every job then succeeded, so trust the
        # per-partition results.
        result = exc.job_status
        jobs = getattr(result, "jobs", None) or []

        # Re-raise unless every partition really did complete and import.
        if (
            not jobs
            or result.failed_jobs
            or not all(j.status == "completed" and j.imported for j in jobs)
        ):
            raise

        print(f"   ! the run reported '{result.status}', but all {len(jobs)} partitions imported")

    # No result means there was nothing to do.
    if result is None:
        print("   = the knowledge graph is already up to date")
    else:
        imported = sum(1 for j in result.jobs if j.imported)
        print(f"   + imported {imported} partition(s)")


# -----------------------------------------------------------------------------
# 2. Explore what was built
# -----------------------------------------------------------------------------
def explore(db):
    heading(
        "Explore the knowledge graph",
        "All of it is ordinary ArangoDB collections. These are AQL queries.",
    )

    p = PROJECT_NAME

    # Nothing to explore until the import has run at least once.
    if not db.has_collection(f"{p}_Entities"):
        sys.exit("No knowledge graph yet. Run this step without arguments first.")

    def show(title, aql):
        """Print a title, then one line per row the AQL query returns."""
        print(f"\n   {title}")

        for row in db.aql.execute(aql):
            print(f"     {row}")

    # How many documents each collection holds.
    print("\n   What got built (collection: documents)")

    for name in ("Documents", "Chunks", "Entities", "Communities", "Relations"):
        print(f"     {p}_{name:<12} {db.collection(f'{p}_{name}').count():>7,}")

    # Which kinds of edges connect which collections.
    show("Edge types in the Relations collection (type: from -> to)", f"""
        FOR e IN {p}_Relations
          COLLECT type = e.type, f = PARSE_IDENTIFIER(e._from).collection,
                  t = PARSE_IDENTIFIER(e._to).collection WITH COUNT INTO n
          SORT n DESC
          RETURN CONCAT(type, ": ", f, " -> ", t, "  x", n)""")

    # The most common entity types.
    show("Entities by type (the ontology chosen in step 2)", f"""
        FOR e IN {p}_Entities
          COLLECT type = e.entity_type WITH COUNT INTO n
          SORT n DESC LIMIT 12
          RETURN CONCAT(type, ": ", n)""")

    # The entities with the most relationships.
    show("Most connected entities (by RELATED_TO edges)", f"""
        FOR r IN {p}_Relations FILTER r.type == "RELATED_TO"
          FOR id IN [r._from, r._to]
            COLLECT entity = id WITH COUNT INTO degree
            SORT degree DESC LIMIT 8
            LET e = DOCUMENT(entity)
            RETURN CONCAT(e.entity_name, " (", e.entity_type, "): ", degree)""")

    # A one-hop traversal from a single entity.
    show("NVIDIA's neighbours (RELATED_TO, either direction)", f"""
        FOR n IN {p}_Entities FILTER n.entity_name == "NVIDIA"
          FOR other, r IN 1 ANY n {p}_Relations FILTER r.type == "RELATED_TO"
            SORT r.weight DESC LIMIT 8
            RETURN r._from == n._id
              ? CONCAT("NVIDIA -[", r.relationship_type, "]-> ", other.entity_name)
              : CONCAT(other.entity_name, " -[", r.relationship_type, "]-> NVIDIA")""")

    # The highest-level community summaries.
    show("Top-level community summaries (what GLOBAL search reads)", f"""
        FOR c IN {p}_Communities SORT c.level DESC, c.occurrence DESC LIMIT 5
          RETURN c.report_json.title""")

    print(f"\n   Explore it yourself: web UI -> database `{DB_NAME}` -> Graphs -> `{p}_kg`")


# -----------------------------------------------------------------------------
# 3. Cancel a running import
# -----------------------------------------------------------------------------
def cancel(ai, project):
    """
    Stop the import running on the platform.

    The SDK doesn't expose the run's ID, but asking for a second run is
    refused with a 409 whose details name the running one.
    """
    path = project.autograph.service_path.rstrip("/")

    try:
        # Ask for a second run, expecting it to be refused.
        ai.communication.send_request(
            "post",
            f"{path}/v1/orchestrate",
            data={"project": PROJECT_NAME, "categories": [CATEGORY]},
        )
        sys.exit("No import was running, and that request may have started one. Run `cancel` again.")

    except Exception as exc:  # the expected 409 "already in progress"
        # Pick the running run's ID (orch_...) out of the error message.
        run_id = next(
            (w.strip("(),.:") for w in str(exc).split() if w.startswith("orch_")),
            None,
        )

        if not run_id:
            raise

    # Cancel that run.
    answer = ai.communication.send_request("delete", f"{path}/v1/orchestrate/{run_id}")
    print(answer.get("message", answer))


# =============================================================================
# Main
# =============================================================================

def main():
    # --- Load settings and connect to ArangoDB ---------------------------------
    verify = load_settings()
    db = connect_db(verify)

    # `python main.py explore`: only explore, then stop.
    if sys.argv[1:] == ["explore"]:
        explore(db)
        return

    # --- Connect to the AI Suite -----------------------------------------------
    ai = connect_ai(verify)

    # Step 2 must have created the project and deployed AutoGraph.
    project = get_project(ai, "Run step 2 first.")

    if not project.autograph.is_deployed:
        sys.exit("AutoGraph is not deployed. Run step 2 first.")

    # `python main.py cancel`: stop the running import, then stop.
    if sys.argv[1:] == ["cancel"]:
        cancel(ai, project)
        return

    # --- Build, then explore ---------------------------------------------------
    try:
        build_knowledge_graph(project, db)
    except AutoGraphBusyError:
        sys.exit("AutoGraph is busy with another job. Wait for it, or stop it with `python main.py cancel`.")

    explore(db)

    print("\nNext: step 4 deploys a retriever to answer questions.  cd ../4_base_retriever && source _run.sh")


if __name__ == "__main__":
    main()
