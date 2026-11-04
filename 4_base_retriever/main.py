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
import os
import sys
from pathlib import Path

from arango_ai_sdk import ArangoAIClient
from arango_ai_sdk.exceptions import ProjectNotFoundError
from arango_ai_sdk.models import QueryType
from dotenv import load_dotenv

# --- Settings (the same names are used in every step) ------------------------
DB_NAME = "sec_filings_py"
PROJECT_NAME = "SEC10K_py"
SECRET_PROFILE_NAME = f"{PROJECT_NAME}-openai"
CHAT_MODEL = "gpt-5.4-mini"
EMBEDDING_MODEL = "text-embedding-3-small"  # must match the model that embedded the graph (step 2)

# The three built-in ways of searching the graph:
MODES = {
    "local": QueryType.LOCAL,      # start at the entities named in the question, walk their relationships
    "global": QueryType.GLOBAL,    # read the community summaries: big-picture questions across all filings
    "unified": QueryType.UNIFIED,  # vector search over text chunks, plus graph context: the safe default
}
SAMPLE_QUESTIONS = [
    ("local", "Who does NVIDIA name as its competitors?"),
    ("global", "What risks do these companies have in common?"),
    ("unified", "How is Microsoft investing in AI?"),
]
ANSWER_STYLE = "Answer in at most 150 words."


def log(message):
    print(message, file=sys.stderr)  # keep stdout for answers only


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


def find_secret_profile(ai, name):
    """Look a secret profile up by name (REST: the SDK can't list profiles yet)."""
    offset = 0
    while True:
        page = ai.communication.send_request("get", "/_platform/acp/v1/secrets", params={"offset": str(offset)})
        for profile in page.get("profiles", []):
            if profile.get("name") == name:
                return profile
        if not page.get("hasMore") or not page.get("profiles"):
            return None
        offset += len(page["profiles"])


# --- The work ------------------------------------------------------------------
def deploy_retriever(ai, project):
    """Start the retriever service, or reuse the one that is already running."""
    retrievers = project.autorag.list()
    if retrievers:
        retriever = retrievers[0]
        log(f"= retriever `{retriever.service_id}` is already deployed")
    else:
        profile = find_secret_profile(ai, SECRET_PROFILE_NAME)
        if not profile:
            sys.exit("No secret profile with the OpenAI key. Run step 2 first.")
        log("+ deploying a retriever (a new pod; this can take a few minutes) ...")
        retriever = project.autorag.deploy(
            chat_api_provider="openai", embedding_api_provider="openai",
            chat_secret_profile_id=profile["profileId"], embedding_secret_profile_id=profile["profileId"],
            chat_model=CHAT_MODEL, embedding_model=EMBEDDING_MODEL,
        ).autorag
        log(f"+ deployed `{retriever.service_id}`")
    if not retriever.wait_until_ready(timeout=600):
        sys.exit("The retriever is not ready after 10 minutes. Run this step again to keep waiting.")
    return retriever


def ask(retriever, question, mode):
    """One question in, one answer out."""
    answer = retriever.ask(question, query_type=MODES[mode], response_instructions=ANSWER_STYLE,
                           show_citations=False)
    return answer.result.strip(), answer.run_id


def print_answer(question, mode, answer, run_id, as_json):
    if as_json:
        print(json.dumps({"question": question, "mode": mode, "answer": answer, "run_id": run_id}))
    else:
        print(answer)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command")
    one = sub.add_parser("ask", help="ask one question")
    one.add_argument("question")
    one.add_argument("--mode", choices=MODES, default="unified")
    one.add_argument("--json", action="store_true", help="print the answer as JSON")
    loop = sub.add_parser("chat", help="ask questions interactively")
    loop.add_argument("--mode", choices=MODES, default="unified")
    args = parser.parse_args()

    verify = load_settings()
    if not verify:
        import urllib3
        urllib3.disable_warnings()
    ai = ArangoAIClient(base_url=os.environ["ARANGO_URL"], username=os.environ["ARANGO_USERNAME"],
                        password=os.environ["ARANGO_PASSWORD"], db_name=DB_NAME, verify=verify)
    try:
        project = ai.project.get(project_name=PROJECT_NAME)
    except ProjectNotFoundError:
        sys.exit("No project yet. Run steps 2 and 3 first.")

    if args.command == "ask":
        retrievers = project.autorag.list()
        if not retrievers:
            sys.exit("No retriever yet. Run `python main.py` (no arguments) first to deploy one.")
        answer, run_id = ask(retrievers[0], args.question, args.mode)
        print_answer(args.question, args.mode, answer, run_id, args.json)
    elif args.command == "chat":
        retriever = deploy_retriever(ai, project)
        log(f"Ask about the 10-K filings ({args.mode} mode). Start a line with local:, global: or "
            "unified: to switch modes. An empty line quits.")
        mode = args.mode
        while question := input("\n? ").strip():
            prefix, _, rest = question.partition(":")
            if prefix.lower() in MODES and rest.strip():
                mode, question = prefix.lower(), rest.strip()
            print(ask(retriever, question, mode)[0])
    else:
        retriever = deploy_retriever(ai, project)
        for mode, question in SAMPLE_QUESTIONS:
            print(f"\n\033[1mQ ({mode.upper()}): {question}\033[0m")
            print(ask(retriever, question, mode)[0])
        log('\nTry your own:  python main.py ask "What does Apple say about China?" --mode local')
        log("Next: step 5 adds a custom retriever for financial figures.  cd ../5_custom_retriever && source _run.sh")


if __name__ == "__main__":
    main()
