"""
Step 4: deploy the built-in RETRIEVER and ask it questions.

The retriever (AutoRAG) is a second service, in its own container, that answers
questions from the knowledge graph. It holds no data of its own: for each question
it embeds the question, searches and traverses the graph in ArangoDB, and has the
chat model write an answer from what it found.

    python main.py                                   deploy (or check) it, then ask sample questions
    python main.py ask "QUESTION" [--mode MODE]      ask one question; MODE = local | global | unified
    python main.py ask "QUESTION" --json             the same, as JSON (for scripts and LLM agents)
    python main.py chat [--mode MODE]                ask questions interactively

The answer goes to stdout and everything else to stderr, so `ask` can be used as
a tool by another program or an LLM agent.
"""
import argparse
import json
import sys
from pathlib import Path

from arango_ai_sdk.models import QueryType

# The settings and helpers shared by every step are in demo_shared_tools.py,
# in the folder above this one.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from demo_shared_tools import (
    CHAT_MODEL,
    EMBEDDING_MODEL,
    ask_retriever,
    connect_ai,
    find_secret_profile,
    get_project,
    load_settings,
    log,
)


# =============================================================================
# Settings for this step
# =============================================================================
#
# DB_NAME, PROJECT_NAME, the models etc. are shared by every step:
# see demo_shared_tools.py.

# The three built-in ways of searching the graph:
MODES = {
    # Start at the entities named in the question, walk their relationships.
    "local": QueryType.LOCAL,

    # Read the community summaries: big-picture questions across all filings.
    "global": QueryType.GLOBAL,

    # Vector search over text chunks, plus graph context: the safe default.
    "unified": QueryType.UNIFIED,
}

# One sample question per mode, asked when the script runs without arguments.
SAMPLE_QUESTIONS = [
    ("local", "Who does NVIDIA name as its competitors?"),
    ("global", "What risks do these companies have in common?"),
    ("unified", "How is Microsoft investing in AI?"),
]


# =============================================================================
# The work
# =============================================================================

# -----------------------------------------------------------------------------
# 1. Deploy the retriever
# -----------------------------------------------------------------------------
def deploy_retriever(ai, project):
    """Start the retriever service, or reuse the one that is already running."""
    retrievers = project.autorag.list()

    if retrievers:
        # Reuse the one that is already running.
        retriever = retrievers[0]
        log(f"= retriever `{retriever.service_id}` is already deployed")

    else:
        # It calls OpenAI with the key step 2 stored.
        profile = find_secret_profile(ai)

        if not profile:
            sys.exit("No secret profile with the OpenAI key. Run step 2 first.")

        log("+ deploying a retriever (a new pod; this can take a few minutes) ...")

        retriever = project.autorag.deploy(
            # Which provider and stored key to use for each model.
            chat_api_provider="openai",
            embedding_api_provider="openai",
            chat_secret_profile_id=profile["profileId"],
            embedding_secret_profile_id=profile["profileId"],

            # Which models to use.
            chat_model=CHAT_MODEL,
            embedding_model=EMBEDDING_MODEL,
        ).autorag
        log(f"+ deployed `{retriever.service_id}`")

    # Deployed or not, wait until the service actually responds.
    if not retriever.wait_until_ready(timeout=600):
        sys.exit("The retriever is not ready after 10 minutes. Run this step again to keep waiting.")

    return retriever


# -----------------------------------------------------------------------------
# 2. Ask questions
# -----------------------------------------------------------------------------
def ask(retriever, question, mode):
    """
    One question in, one answer out.

    Returns the answer text and the ID of the retriever's run.
    """
    return ask_retriever(retriever, question, MODES[mode])


def print_answer(question, mode, answer, run_id, as_json):
    """Print the answer to stdout, as plain text or as JSON."""
    if as_json:
        print(json.dumps({"question": question, "mode": mode, "answer": answer, "run_id": run_id}))
    else:
        print(answer)


# =============================================================================
# Main
# =============================================================================

def main():
    # --- Command line ----------------------------------------------------------
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command")

    # `ask`: one question, one answer.
    one = sub.add_parser("ask", help="ask one question")
    one.add_argument("question")
    one.add_argument("--mode", choices=MODES, default="unified")
    one.add_argument("--json", action="store_true", help="print the answer as JSON")

    # `chat`: ask questions interactively.
    loop = sub.add_parser("chat", help="ask questions interactively")
    loop.add_argument("--mode", choices=MODES, default="unified")

    args = parser.parse_args()

    # --- Load settings and connect to the AI Suite ----------------------------
    verify = load_settings()
    ai = connect_ai(verify)

    project = get_project(ai, "Run steps 2 and 3 first.")

    # --- `ask`: answer one question with the retriever already deployed ------
    if args.command == "ask":
        retrievers = project.autorag.list()

        if not retrievers:
            sys.exit("No retriever yet. Run `python main.py` (no arguments) first to deploy one.")

        answer, run_id = ask(retrievers[0], args.question, args.mode)
        print_answer(args.question, args.mode, answer, run_id, args.json)

    # --- `chat`: a question-and-answer loop -----------------------------------
    elif args.command == "chat":
        retriever = deploy_retriever(ai, project)

        log(
            f"Ask about the 10-K filings ({args.mode} mode). Start a line with local:, global: or "
            "unified: to switch modes. An empty line quits."
        )

        mode = args.mode

        while question := input("\n? ").strip():
            # A line like "global: ..." switches to that mode.
            prefix, _, rest = question.partition(":")

            if prefix.lower() in MODES and rest.strip():
                mode = prefix.lower()
                question = rest.strip()

            print(ask(retriever, question, mode)[0])

    # --- No arguments: deploy, then ask the sample questions ------------------
    else:
        retriever = deploy_retriever(ai, project)

        for mode, question in SAMPLE_QUESTIONS:
            print(f"\n\033[1mQ ({mode.upper()}): {question}\033[0m")
            print(ask(retriever, question, mode)[0])

        log('\nTry your own:  python main.py ask "What does Apple say about China?" --mode local')
        log("Next: step 5 adds a custom retriever for financial figures.  cd ../5_custom_retriever && source _run.sh")


if __name__ == "__main__":
    main()
