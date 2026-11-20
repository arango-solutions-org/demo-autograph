"""
Step 0 (optional): check your machine before a local install, and check the platform after it.

    python main.py check     can this machine run the platform locally?
    python main.py save-env  save the local platform's settings to ../.env (if it has none)
    python main.py verify    is a platform answering at ARANGO_URL?

_run.sh runs `check`, then Arango's official installer, then `save-env` and `verify`.
"""
import os, sys, shutil, socket, subprocess, urllib3, fupi
from arango import ArangoClient
from arango_ai_sdk import ArangoAIClient
from dotenv import dotenv_values
from pathlib import Path

# Not `import setup`: it insists on the OpenAI key and email, which step 0 doesn't need yet.
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
LOCAL_ENV = """# Written by step 0 for the local platform it installed.
ARANGO_URL=https://127.0.0.1:8529
ARANGO_USERNAME=root
ARANGO_PASSWORD=test

# Fill these in before step 1 (both required):
OPENAI_API_KEY=
MY_EMAIL=
"""


def run(*command):
    """A command's output, or None if it fails or isn't installed."""
    result = subprocess.run(command, capture_output=True, text=True) if shutil.which(command[0]) else None
    return result.stdout.strip() if result and result.returncode == 0 else None


def check():
    """Arango's quick-start needs: Docker with 4+ CPUs and 8+ GB, 50+ GB free disk, port 8529 free."""
    info = run("docker", "info", "--format", "{{.NCPU}} {{.MemTotal}}")  # CPUs, memory in bytes
    cpus, mem_gb = (int(info.split()[0]), int(info.split()[1]) / 1024**3) if info else (0, 0)
    with socket.socket() as s:
        port_free = s.connect_ex(("127.0.0.1", 8529)) != 0
    checks = [
        (info is not None, "Docker is installed and running"),
        (cpus >= 4, f"Docker has {cpus} CPUs (needs 4+)"),
        (mem_gb >= 7.5, f"Docker has {mem_gb:.1f} GB of memory (needs 8+)"),
        (shutil.disk_usage(os.path.expanduser("~")).free / 1024**3 >= 50, "50+ GB of free disk (mostly container images)"),
        (port_free, "port 8529 is free (if not: another ArangoDB? see `lsof -i:8529`)"),
    ]
    for ok, message in checks:
        print(f"  {'ok  ' if ok else 'FAIL'}  {message}")
    for tool in ("kubectl", "helm", "kind"):
        print(f"  {'ok  ' if shutil.which(tool) else 'info'}  {tool}: {'installed' if shutil.which(tool) else 'missing (the installer adds it)'}")
    if run("kubectl", "cluster-info"):  # the installer installs INTO whatever cluster kubectl points at
        print(f"  NOTE  kubectl points at a running cluster, `{run('kubectl', 'config', 'current-context')}`: the installer will install INTO it.")
    if not all(ok for ok, _ in checks):
        sys.exit("\nFix the FAIL lines before installing (Docker limits: Docker Desktop -> Settings -> Resources).")
    print("\nThis machine can run the platform locally.")


def save_env():
    """Save the installer's default settings to ../.env, unless it already points at a platform."""
    text = ENV_FILE.read_text() if ENV_FILE.is_file() else ""
    if "ARANGO_URL" not in text:
        ENV_FILE.write_text(text + LOCAL_ENV)
        print(f"\nSaved the local platform's settings to {ENV_FILE}:\n{LOCAL_ENV}")


def verify():
    """Is the database answering? Is the AI Suite control plane answering?"""
    env = dotenv_values(ENV_FILE) if ENV_FILE.is_file() else {}
    url, user = env.get("ARANGO_URL") or "https://127.0.0.1:8529", env.get("ARANGO_USERNAME") or "root"
    password = env.get("ARANGO_PASSWORD") or "test"                     # defaults: the local install
    verify_tls = "127.0.0.1" not in url and "localhost" not in url       # a local install uses a self-signed certificate
    urllib3.disable_warnings()                                           # no "unverified HTTPS" warning on every request
    print(f"Connecting to {url} as {user} ...")
    db = ArangoClient(hosts=url, verify_override=verify_tls).db("_system", username=user, password=password)
    print(f"  ok    ArangoDB {db.version()} is answering")
    ai = ArangoAIClient(url, user, password, "_system", verify=verify_tls)
    ai.communication.send_request("get", "/_platform/acp/v1/secrets")  # any cheap read
    print("  ok    the AI Suite control plane is answering")
    print(f"\nReady for step 1. Make sure {ENV_FILE} has your OPENAI_API_KEY and MY_EMAIL.")


{"check": check, "save-env": save_env, "verify": verify}[sys.argv[1]]()
