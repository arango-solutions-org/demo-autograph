"""
Settings and helpers shared by every step of the AutoGraph demo.

Each main.py starts with `import fupi` (which puts this folder on Python's path),
then `from demo_shared_tools import ...`. Change a setting here and every step picks it up.
"""
import os, urllib3
from pathlib import Path
from dotenv import load_dotenv
from arango import ArangoClient
from arango_ai_sdk import ArangoAIClient

ROOT = Path(__file__).parent
load_dotenv(ROOT / ".env")  # ARANGO_URL, ARANGO_USERNAME, ARANGO_PASSWORD, OPENAI_API_KEY, MY_EMAIL

# --- Demo settings -----------------------------------------------------------
DB_NAME = "sec_filings_py"                    # the ArangoDB database everything lives in
PROJECT_NAME = "SEC10K_py"                    # the AI Suite project; also the prefix of every collection it creates
CATEGORY = "annual_reports"                   # label grouping the uploaded files inside the project
SECRET_PROFILE_NAME = f"{PROJECT_NAME}-openai"  # name the OpenAI key is stored under on the platform
CHAT_MODEL = "gpt-5.4-mini"                   # the LLM that reads text and writes summaries and answers
EMBEDDING_MODEL = "text-embedding-3-small"    # text -> vectors; must be the same in every step
ANSWER_STYLE = "Answer in at most 150 words." # extra instructions sent with every question (steps 4, 5)
SEC_USER_AGENT = "Arango AutoGraph demo"      # how we introduce ourselves to SEC EDGAR (plus MY_EMAIL)

DATA_DIR = ROOT / "data"                      # generated data: raw SEC downloads + Markdown files
FILINGS_DIR = DATA_DIR / "sec_markdown"       # one Markdown file per filing: written by step 1, uploaded by step 2

# Title line step 1 puts on every 10-K, e.g. "# Apple Inc. (AAPL) Form 10-K, fiscal year ended 2025-09-27"
FILING_TITLE = r"# (.+) \((\w+)\) Form 10-K, fiscal year ended (\d{4}-\d{2}-\d{2})"  # -> company, ticker, year end

# --- Connecting --------------------------------------------------------------
URL, USER, PASSWORD = os.getenv("ARANGO_URL"), os.getenv("ARANGO_USERNAME"), os.getenv("ARANGO_PASSWORD")
VERIFY_TLS = os.getenv("ARANGO_VERIFY_TLS", "true").lower() != "false"  # false for step 0's self-signed local install
urllib3.disable_warnings()                    # no "unverified HTTPS" warning on every request


def connect_db(db_name=DB_NAME):
    """python-arango database handle: AQL queries and database admin."""
    return ArangoClient(hosts=URL, verify_override=VERIFY_TLS).db(db_name, username=USER, password=PASSWORD)


def connect_ai(db_name=DB_NAME):
    """AI Suite client, bound to one database ("_system" for platform-wide things like secrets)."""
    return ArangoAIClient(URL, USER, PASSWORD, db_name, verify=VERIFY_TLS)


def find_secret_profile(ai, name=SECRET_PROFILE_NAME):
    """Look up a secret profile by name (no SDK call for this yet: REST, paged)."""
    offset = 0
    while True:
        page = ai.communication.send_request("get", "/_platform/acp/v1/secrets", params={"offset": str(offset)})
        profiles = page.get("profiles", [])
        match = next((p for p in profiles if p["name"] == name), None)
        if match or not page.get("hasMore") or not profiles:
            return match
        offset += len(profiles)


# --- Output ------------------------------------------------------------------
def heading(title, why=""):
    """Bold cyan section title, plus a one-line explanation."""
    print(f"\n\033[1;36m== {title}\033[0m" + (f"\n   {why}" if why else ""))


def progress(describe):
    """on_progress callback for long platform jobs: prints the status only when it changes."""
    last = [None]
    def show(status):
        line = describe(status)
        if line != last[0]:
            print(f"   . {line}", flush=True)
            last[0] = line
    return show
