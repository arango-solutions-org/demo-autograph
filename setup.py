"""
Settings shared by every step of the AutoGraph demo: names, models, paths, and
your settings from .env. No Arango code here: each step's main.py does that itself.

Each main.py starts with `import fupi` (which puts this folder on Python's path), then
`import setup as my`, and uses `my.ARANGO_DB_NAME`, `my.ARANGO_URL` ... Change a setting here and every step picks it up.
"""
import os, urllib3
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).parent
DATA_DIR = ROOT / "data" 
FILINGS_DIR  = DATA_DIR / "sec_markdown"

# --- Demo settings -----------------------------------------------------------
ARANGO_DB_NAME      = "demo_sec_filing"                # the ArangoDB database everything lives in
CDP_PROJECT_NAME    = "sec_filings"                    # the AI Suite project; also the prefix of every collection it creates
CDP_CATEGORY        = "sec_filings"                    # label grouping the uploaded files inside the project
CDP_SECRET_NAME     = "openai_demo"                    # name the OpenAI key is stored under on the platform
CDP_CHAT_MODEL      = "gpt-5.4-mini"                   # the LLM that reads text and writes summaries and answers
CDP_EMBEDDING_MODEL = "text-embedding-3-small"         # text -> vectors; must be the same in every step
CDP_ANSWER_STYLE    = "Answer in at most 150 words."   # extra instructions sent with every question (steps 4, 5)

load_dotenv(ROOT / ".env")
MY_EMAIL        = os.getenv("MY_EMAIL", None)    # For the SEC EDGAR data pull (REQUIRED by the SEC)
SEC_USER_AGENT  = "Arango AutoGraph demo"        # how we introduce ourselves to SEC EDGAR 


# --- Arango settings (defaults for new docker installation) ---------------------
ARANGO_URL      = os.getenv("ARANGO_URL",      "https://127.0.0.1:8529")
ARANGO_USERNAME = os.getenv("ARANGO_USERNAME", "root") 
ARANGO_PASSWORD = os.getenv("ARANGO_PASSWORD", "test") 
OPENAI_API_KEY  = os.getenv("OPENAI_API_KEY",  None)  # for the AI Suite; must be set in .env; REQUIRED


# --- Other setup variables ------------------------------------------------------
VERIFY_TLS      = "127.0.0.1" not in ARANGO_URL and "localhost" not in ARANGO_URL 
urllib3.disable_warnings()   # no "unverified HTTPS" warning on every request


# --- Required environment variable check ----------------------------------------
if not MY_EMAIL or not OPENAI_API_KEY:
    raise RuntimeError("You must set MY_EMAIL and OPENAI_API_KEY in .env before running this demo.")


# --- Shortcuts for terminal updates ---------------------------------------------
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
