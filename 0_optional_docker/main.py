"""
Step 0 (optional): check your machine before a local install, and check the platform after it.

    python main.py check     can this machine run the platform locally?
    python main.py save-env  save the local platform's settings to ../.env (if it has none)
    python main.py verify    is a platform answering at ARANGO_URL?

_run.sh runs `check`, then Arango's official installer, then `save-env` and `verify`.
"""
import os, sys, shutil, socket, subprocess, fupi
from demo_shared_tools import ROOT, URL, USER, connect_db, connect_ai

ENV_FILE = ROOT / ".env"
LOCAL_ENV = """# Written by step 0 for the local platform it installed.
ARANGO_URL=https://127.0.0.1:8529
ARANGO_USERNAME=root
ARANGO_PASSWORD=test
ARANGO_VERIFY_TLS=false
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
    print(f"Connecting to {URL} as {USER} ...")
    print(f"  ok    ArangoDB {connect_db('_system').version()} is answering")
    connect_ai("_system").communication.send_request("get", "/_platform/acp/v1/secrets")  # any cheap read
    print("  ok    the AI Suite control plane is answering")
    print("\nReady for step 1 (it asks for your OpenAI key and email if .env doesn't have them).")


{"check": check, "save-env": save_env, "verify": verify}[sys.argv[1]]()
