"""
Settings and helpers shared by every step of the AutoGraph demo.

Each step's main.py imports what it needs from here, so the database name, the
project name, the models and the connection code are defined exactly once.
Change a setting here and every step picks it up.

The step folders sit one level below this file, so each main.py first adds this
folder to Python's import path:

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from demo_shared_tools import DB_NAME, load_settings, ...

Only the standard library is imported at the top of this file. The database
drivers (python-arango, arango-ai-sdk) and python-dotenv are imported inside the
functions that use them, so a step that doesn't need them (step 1) doesn't
pay for the import.
"""
import os
import re
import sys
import time
from pathlib import Path


# =============================================================================
# Settings (used by every step)
# =============================================================================

# This folder: the root of the demo.
REPO_ROOT = Path(__file__).resolve().parent

# The ArangoDB database everything lives in.
DB_NAME = "sec_filings_py"

# The AI Suite project. Its name is also the prefix of every collection it creates.
PROJECT_NAME = "SEC10K_py"

# A label grouping the uploaded files inside the project.
CATEGORY = "annual_reports"

# Name under which the OpenAI key is stored on the platform.
SECRET_PROFILE_NAME = f"{PROJECT_NAME}-openai"

# The LLM that reads text and writes summaries and answers.
CHAT_MODEL = "gpt-5.4-mini"

# The model that turns text into vectors for similarity search.
# It must be the same in every step: the retriever embeds questions with it,
# and they are compared with the vectors AutoGraph made in steps 2 and 3.
EMBEDDING_MODEL = "text-embedding-3-small"

# Generated data only, no code: the raw SEC downloads and the Markdown 10-Ks.
DATA_DIR = REPO_ROOT / "data"

# The Markdown 10-Ks: written by step 1, uploaded by step 2.
FILINGS_DIR = DATA_DIR / "10k_markdown"

# Extra instructions sent to the chat model with every question (steps 4 and 5).
ANSWER_STYLE = "Answer in at most 150 words."

# How we introduce ourselves to SEC EDGAR, together with MY_EMAIL.
SEC_USER_AGENT = "Arango AutoGraph demo"


# =============================================================================
# The title line of each 10-K Markdown file
# =============================================================================
#
# Step 1 puts this line first in every file. Step 1 reads it back to show
# what was downloaded, and step 5 reads it from the knowledge graph to link
# financial figures to the right 10-K.

# e.g. "# Apple Inc. (AAPL) Form 10-K, fiscal year ended 2025-09-27"
FILING_TITLE_PATTERN = r"# (.+) \((\w+)\) Form 10-K, fiscal year ended (\d{4}-\d{2}-\d{2})"


def filing_title(company, ticker, fiscal_year_end):
    """The title line for one 10-K (without the trailing newline)."""
    return f"# {company} ({ticker}) Form 10-K, fiscal year ended {fiscal_year_end}"


def parse_filing_title(line):
    """
    Read a title line back.

    Returns (company, ticker, fiscal year end), or None if the line isn't a title.
    """
    match = re.match(FILING_TITLE_PATTERN, line)

    if match:
        return match.groups()

    return None


# =============================================================================
# Settings from .env
# =============================================================================

def find_env_file():
    """
    The nearest .env: in the running script's folder, or any folder above it.

    If there is none yet, the place it should go: the demo root, shared by every step.
    """
    # The folder of the script being run (e.g. 2_corpus_graph/).
    main_script = getattr(sys.modules["__main__"], "__file__", None)

    if main_script:
        here = Path(main_script).resolve().parent
    else:
        here = REPO_ROOT

    # Walk up until we find one.
    for folder in (here, *here.parents):
        if (folder / ".env").is_file():
            return folder / ".env"

    return REPO_ROOT / ".env"


def load_env():
    """Load the nearest .env into os.environ. Variables already set in the shell win."""
    from dotenv import load_dotenv

    env_file = find_env_file()

    if env_file.is_file():
        load_dotenv(env_file)


def check_settings(*extra):
    """
    Stop early, with a clear message, if a required setting is missing.

    The database settings are always required; pass the names of any others
    this step needs (e.g. "OPENAI_API_KEY").
    """
    needed = ("ARANGO_URL", "ARANGO_USERNAME", "ARANGO_PASSWORD", *extra)
    missing = [key for key in needed if not os.environ.get(key)]

    if missing:
        sys.exit(
            f"Missing settings: {', '.join(missing)}. "
            "Put them in a .env file (see the main README)."
        )


def tls_verify():
    """
    Whether to verify the platform's TLS certificate.

    A local install (step 0) uses a self-signed certificate: set
    ARANGO_VERIFY_TLS=false to skip verification. In that case we also silence
    the warning the HTTP library would otherwise print on every request.
    """
    verify = os.environ.get("ARANGO_VERIFY_TLS", "true").lower() != "false"

    if not verify:
        import urllib3
        urllib3.disable_warnings()

    return verify


def load_settings(*extra):
    """
    The usual start of a step: load .env, check the settings, decide on TLS.

    Returns whether TLS certificates should be verified.
    """
    load_env()
    check_settings(*extra)

    return tls_verify()


def arango_credentials():
    """(url, username, password) of the platform, from the settings."""
    return (
        os.environ["ARANGO_URL"],
        os.environ["ARANGO_USERNAME"],
        os.environ["ARANGO_PASSWORD"],
    )


# =============================================================================
# Connecting
# =============================================================================

def connect_db(verify, db_name=DB_NAME):
    """A python-arango database handle, for AQL queries and database admin."""
    from arango import ArangoClient

    url, user, password = arango_credentials()

    client = ArangoClient(hosts=url, verify_override=verify)

    return client.db(db_name, username=user, password=password)


def connect_ai(verify, db_name=DB_NAME):
    """
    An AI Suite client. It signs in once and is bound to `db_name`.

    Pass db_name=None for a client on `_system`, for things that belong to the
    whole platform rather than one database (such as secret profiles).
    """
    from arango_ai_sdk import ArangoAIClient

    url, user, password = arango_credentials()

    options = {}

    if db_name is not None:
        options["db_name"] = db_name

    return ArangoAIClient(
        base_url=url,
        username=user,
        password=password,
        verify=verify,
        **options,
    )


def get_project(ai, run_first):
    """
    Our AI Suite project. If it doesn't exist yet, stop and say which steps to run.

    e.g. get_project(ai, "Run step 2 first.")
    """
    from arango_ai_sdk.exceptions import ProjectNotFoundError

    try:
        return ai.project.get(project_name=PROJECT_NAME)
    except ProjectNotFoundError:
        sys.exit(f"No project yet. {run_first}")


def find_secret_profile(ai, name=SECRET_PROFILE_NAME):
    """
    Look a secret profile up by name.

    The SDK can't list profiles yet, so we call the control plane's REST
    endpoint through the SDK's signed-in connection. Results are paged.
    """
    offset = 0

    while True:
        # Fetch one page of profiles.
        page = ai.communication.send_request(
            "get",
            "/_platform/acp/v1/secrets",
            params={"offset": str(offset)},
        )

        # Is the one we want on this page?
        for profile in page.get("profiles", []):
            if profile.get("name") == name:
                return profile

        # No more pages: it doesn't exist.
        if not page.get("hasMore") or not page.get("profiles"):
            return None

        # Move on to the next page.
        offset += len(page["profiles"])


# =============================================================================
# Asking the retriever
# =============================================================================

def ask_retriever(retriever, question, query_type):
    """
    Ask the built-in retriever (step 4) one question.

    Returns the answer text and the ID of the retriever's run.
    """
    answer = retriever.ask(
        question,
        query_type=query_type,
        response_instructions=ANSWER_STYLE,
        show_citations=False,
    )

    return answer.result.strip(), answer.run_id


# =============================================================================
# SEC EDGAR
# =============================================================================

def sec_contact_email():
    """
    Your email, from MY_EMAIL in the nearest .env.

    This is an SEC requirement, not an Arango one: SEC EDGAR asks every program
    that downloads from it to identify itself with a contact email
    (https://www.sec.gov/os/accessing-edgar-data).

    It's sent only to the SEC, in the User-Agent header.
    """
    load_env()

    email = os.environ.get("MY_EMAIL", "").strip()

    # Stop with a clear explanation if it's missing.
    if "@" not in email:
        sys.exit(
            "MY_EMAIL is not set. The SEC (not Arango) requires anyone downloading from EDGAR to\n"
            "identify themselves with a contact email: https://www.sec.gov/os/accessing-edgar-data\n"
            "Add a line like this to autograph/.env, then run again:\n\n"
            "    MY_EMAIL=you@example.com\n"
        )

    return email


# =============================================================================
# Output
# =============================================================================

def heading(title, why):
    """Print a bold cyan section title, followed by a one-line explanation."""
    print(f"\n\033[1;36m== {title}\033[0m\n   {why}")


def log(message):
    """
    Print a status message to stderr.

    Steps 4 and 5 keep stdout for answers only, so another program (or an LLM
    agent) can use them as a tool.
    """
    print(message, file=sys.stderr)


def progress(describe):
    """
    Build an on_progress callback for a long platform job.

    The SDK calls it on every poll. To keep the output short, we print only
    when the status line changes, plus a heartbeat every 5 minutes.

    `describe` turns a status object into the one-line text to print.
    """
    started = time.monotonic()
    last = {"line": None, "minute": 0}

    def show(status):
        line = describe(status)
        minute = int((time.monotonic() - started) // 60)

        changed = line != last["line"]
        heartbeat_due = minute >= last["minute"] + 5

        if changed or heartbeat_due:
            print(f"   . {line}  ({minute} min)", flush=True)
            last.update(line=line, minute=minute)

    return show
