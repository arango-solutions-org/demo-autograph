"""
Step 4: deploy the built-in RETRIEVER and ask it questions.

The retriever (AutoRAG) is a second service, in its own container. It holds no data:
for each question it embeds the question, searches and traverses the knowledge graph
in ArangoDB, and has the chat model write an answer from what it found.

    python main.py                                  deploy it (if needed), then ask sample questions
    python main.py ask "QUESTION" [--mode MODE]     one question; MODE = local | global | unified (default)
    python main.py ask "QUESTION" --json            the same, as JSON (for scripts and LLM agents)
    python main.py chat [--mode MODE]               ask interactively; prefix a line with "global:" etc. to switch
"""
import sys, json, fupi
from arango_ai_sdk.models import QueryType
from demo_shared_tools import *  # PROJECT_NAME, models, ANSWER_STYLE, connect_ai, find_secret_profile ...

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

args = sys.argv[1:]
command = args[0] if args else None                                       # None | "ask" | "chat"
mode = args[args.index("--mode") + 1] if "--mode" in args else "unified"

ai = connect_ai()
project = ai.project.get(project_name=PROJECT_NAME)


def ask(question, mode):
    answer = retriever.ask(question, query_type=MODES[mode], response_instructions=ANSWER_STYLE, show_citations=False)
    return answer.result.strip(), answer.run_id  # run_id: the logged query in SEC10K_py_Runs


# Deploy the retriever, or reuse the one already running
if not project.autorag.list():
    print("+ deploying a retriever (a new pod; this can take a few minutes) ...", file=sys.stderr)
    profile_id = find_secret_profile(ai)["profileId"]  # the OpenAI key step 2 stored
    project.autorag.deploy(
        chat_api_provider="openai", chat_model=CHAT_MODEL, chat_secret_profile_id=profile_id,
        embedding_api_provider="openai", embedding_model=EMBEDDING_MODEL, embedding_secret_profile_id=profile_id)
retriever = project.autorag.list()[0]
retriever.wait_until_ready(timeout=600)


if command == "ask":  # one question in, one answer out (stdout only: usable as a tool by an LLM agent)
    question = args[1]
    answer, run_id = ask(question, mode)
    print(json.dumps({"question": question, "mode": mode, "answer": answer, "run_id": run_id}) if "--json" in args else answer)

elif command == "chat":  # question-and-answer loop; an empty line quits
    print(f"Ask about the 10-K filings ({mode} mode). Start a line with local:, global: or unified: to switch.")
    while question := input("\n? ").strip():
        prefix, _, rest = question.partition(":")
        if prefix.lower() in MODES and rest.strip():
            mode, question = prefix.lower(), rest.strip()
        print(ask(question, mode)[0])

else:  # no arguments: one sample question per mode
    for mode, question in SAMPLE_QUESTIONS:
        print(f"\n\033[1mQ ({mode.upper()}): {question}\033[0m")
        print(ask(question, mode)[0])
    print('\nTry your own:  python main.py ask "What does Apple say about China?" --mode local')
    print("Next: step 5 adds a custom retriever for financial figures.  cd ../5_custom_retriever && source _run.sh")
