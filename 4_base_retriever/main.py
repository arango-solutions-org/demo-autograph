"""
Step 4: deploy the built-in RETRIEVER and ask it questions.

The retriever (AutoRAG) is a second service, in its own container. It holds no data:
for each question it embeds the question, searches and traverses the knowledge graph
in ArangoDB, and has the chat model write an answer from what it found.

It deploys the retriever (or reuses the one running), then asks each question in QUESTIONS.
"""
import fupi
from arango_ai_sdk.models import QueryType
from arango_ai_sdk import ArangoAIClient
import setup as my  # demo settings, and your settings from .env

QUESTIONS = [  # (mode, question): one per mode; add your own
    (QueryType.LOCAL, "Who does NVIDIA name as its competitors?"),        # LOCAL: start at the entities named in the question, walk their relationships
    (QueryType.GLOBAL, "What risks do these companies have in common?"),  # GLOBAL: read the community summaries: big-picture questions across all filings
    (QueryType.UNIFIED, "How is Microsoft investing in AI?"),             # UNIFIED: vector search over text chunks, plus graph context: the safe default
]

ai = ArangoAIClient(my.ARANGO_URL, my.ARANGO_USERNAME, my.ARANGO_PASSWORD, my.ARANGO_DB_NAME, verify=my.VERIFY_TLS)
ai.communication._client.request_timeout = 300  # answers can take over a minute; the SDK's default timeout is 60 s
project = ai.project.get(project_name=my.CDP_PROJECT_NAME)



# 1. Deploy the retriever, or reuse the one already running
if not project.autorag.list():
    print("+ deploying a retriever (a new pod; this can take a few minutes) ...")

    profiles = ai.communication.send_request("get", "/_platform/acp/v1/secrets")["profiles"] 
    profile_id = next(p["profileId"] for p in profiles if p["name"] == my.CDP_SECRET_NAME)  # the OpenAI key step 2 stored
    
    project.autorag.deploy(
        chat_api_provider="openai", 
        chat_model=my.CDP_CHAT_MODEL, 
        chat_secret_profile_id=profile_id,
        embedding_api_provider="openai", 
        embedding_model=my.CDP_EMBEDDING_MODEL, 
        embedding_secret_profile_id=profile_id
        )
retriever = project.autorag.list()[0]
retriever.wait_until_ready(timeout=600)



# 2. Ask Test Questions: one call per question
for mode, question in QUESTIONS:
    print(f"\n\033[1mQ ({mode.name}): {question}\033[0m")
    answer = retriever.ask(question, query_type=mode, response_instructions=my.CDP_ANSWER_STYLE, show_citations=False)
    print(answer.result.strip())

print("\nNext: step 5 adds a custom retriever for financial figures.  cd ../5_custom_retriever && source _run.sh")
