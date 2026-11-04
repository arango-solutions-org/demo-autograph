"""
Step 0 (optional): check your machine before a local install, and check the
platform after it.

    python main.py check     can this machine run the platform locally?
    python main.py verify    is a platform answering at ARANGO_URL (default https://127.0.0.1:8529)?

_run.sh runs `check`, then Arango's official installer, then `verify`.
"""
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv

# What Arango's quick-start guide asks for (docs.arango.ai/get-started/).
MIN_DOCKER_CPUS, MIN_DOCKER_MEMORY_GB, MIN_FREE_DISK_GB = 4, 8, 50
LOCAL_URL, LOCAL_USER, LOCAL_PASSWORD = "https://127.0.0.1:8529", "root", "test"  # the installer's defaults


def run(*command):
    """Run a command; return its output, or None if it fails or isn't installed."""
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=20, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def check():
    problems = []

    def report(ok, message):
        print(f"  {'ok  ' if ok else 'FAIL'}  {message}")
        if not ok:
            problems.append(message)

    print(f"Checking this machine ({platform.system()} {platform.machine()}):")
    report(shutil.which("docker") is not None, "Docker is installed")
    info = run("docker", "info", "--format", "{{.NCPU}} {{.MemTotal}}")
    report(info is not None, "Docker is running")
    if info:
        cpus, memory = info.split()
        report(int(cpus) >= MIN_DOCKER_CPUS, f"Docker has {cpus} CPUs (needs {MIN_DOCKER_CPUS}+)")
        gb = int(memory) / 1024**3
        report(gb >= MIN_DOCKER_MEMORY_GB - 0.5, f"Docker has {gb:.1f} GB of memory (needs {MIN_DOCKER_MEMORY_GB}+)")
    free_gb = shutil.disk_usage(Path.home()).free / 1024**3
    report(free_gb >= MIN_FREE_DISK_GB, f"{free_gb:.0f} GB of free disk (needs {MIN_FREE_DISK_GB}+, mostly container images)")
    for tool in ("kubectl", "helm", "kind"):
        print(f"  {'ok  ' if shutil.which(tool) else 'info'}  {tool}: "
              f"{'installed' if shutil.which(tool) else 'missing (the installer adds it, with Homebrew on macOS)'}")
    # The installer installs into whatever cluster kubectl points at, if one answers.
    context = run("kubectl", "config", "current-context")
    if context and run("kubectl", "cluster-info") is not None:
        print(f"  NOTE  kubectl points at a running cluster, `{context}`: the installer will install INTO it.\n"
              "        Switch context first if that is not what you want. With no reachable cluster it creates\n"
              "        a new kind cluster called `arango-platform`.")
    else:
        print("  ok    no reachable Kubernetes cluster: the installer will create a kind cluster `arango-platform`")
    if problems:
        sys.exit(f"\n{len(problems)} problem(s). Fix them before installing (Docker Desktop -> Settings -> Resources).")
    print("\nThis machine can run the platform locally.")


def verify():
    here = Path(__file__).resolve().parent
    for folder in (here, *here.parents):
        if (folder / ".env").is_file():
            load_dotenv(folder / ".env")
            break
    url = os.environ.get("ARANGO_URL", LOCAL_URL)
    user = os.environ.get("ARANGO_USERNAME", LOCAL_USER)
    password = os.environ.get("ARANGO_PASSWORD", LOCAL_PASSWORD)
    verify_tls = os.environ.get("ARANGO_VERIFY_TLS", "false" if "127.0.0.1" in url else "true").lower() != "false"
    if not verify_tls:
        import urllib3
        urllib3.disable_warnings()
    from arango import ArangoClient
    from arango_ai_sdk import ArangoAIClient

    print(f"Connecting to {url} as {user} ...")
    try:
        version = ArangoClient(hosts=url, verify_override=verify_tls).db(
            "_system", username=user, password=password).version()
        print(f"  ok    ArangoDB {version} is answering")
    except Exception as exc:
        sys.exit(f"  FAIL  no database at {url}: {exc}\n"
                 "        For a local install, is the port-forward running?\n"
                 "        kubectl port-forward -n arango service/deployment-ea 8529:8529")
    try:
        ai = ArangoAIClient(base_url=url, username=user, password=password, verify=verify_tls)
        ai.communication.send_request("get", "/_platform/acp/v1/secrets")
        print("  ok    the AI Suite control plane is answering")
    except Exception as exc:
        sys.exit(f"  FAIL  the database answers but the AI Suite does not: {exc}")
    if url == LOCAL_URL:
        print("\nPut these lines in demos/autograph/.env (plus your OpenAI key and email):\n")
        print(f"ARANGO_URL={LOCAL_URL}\nARANGO_USERNAME={LOCAL_USER}\nARANGO_PASSWORD={LOCAL_PASSWORD}\n"
              "ARANGO_VERIFY_TLS=false\nOPENAI_API_KEY=sk-...\n"
              "MY_EMAIL=you@example.com   # for the SEC (not Arango): needed to download filings")
    print("\nReady for step 1.")


if __name__ == "__main__":
    {"check": check, "verify": verify}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: sys.exit(__doc__))()
