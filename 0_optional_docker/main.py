"""
Step 0 (optional): check your machine before a local install, and check the
platform after it.

    python main.py check     can this machine run the platform locally?
    python main.py save-env  save the local platform's settings to .env (if it has none)
    python main.py verify    is a platform answering at ARANGO_URL (default https://127.0.0.1:8529)?

_run.sh runs `check`, then Arango's official installer, then `save-env` and `verify`.
"""
import os
import platform
import shutil
import socket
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
    # The installer needs 127.0.0.1:8529 free for its port-forward (another ArangoDB often holds it).
    with socket.socket() as sock:
        port_busy = sock.connect_ex(("127.0.0.1", 8529)) == 0
    holder = run("docker", "ps", "--filter", "publish=8529", "--format", "{{.Names}} ({{.Image}})") if port_busy else ""
    report(not port_busy, "port 8529 is free" if not port_busy else
           f"port 8529 is in use{' by Docker container ' + holder if holder else ''}: "
           f"{'docker stop ' + holder.split()[0] if holder else 'see lsof -i:8529'}")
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
        sys.exit(f"\n{len(problems)} problem(s). Fix them before installing (each line says how; for Docker limits: Docker Desktop -> Settings -> Resources).")
    print("\nThis machine can run the platform locally.")


LOCAL_ENV = f"""# Written by step 0 for the local platform it installed.
ARANGO_URL={LOCAL_URL}
ARANGO_USERNAME={LOCAL_USER}
ARANGO_PASSWORD={LOCAL_PASSWORD}

# The local platform uses a self-signed certificate.
ARANGO_VERIFY_TLS=false
"""
TODO_ENV = """
# Fill these in before step 1:
# your OpenAI API key (AutoGraph and the retrievers call OpenAI with it)
OPENAI_API_KEY=

# your email, for the SEC (not Arango): needed to download filings
MY_EMAIL=
"""


def save_local_env(env_file):
    """Save the local platform's settings to .env: a new file, or added to one without them."""
    if not env_file.is_file():
        env_file.write_text(LOCAL_ENV + TODO_ENV)
        print(f"\nSaved the local platform's settings to {env_file}:\n")
    elif "ARANGO_URL" not in env_file.read_text():
        with env_file.open("a") as f:
            f.write("\n" + LOCAL_ENV)
        print(f"\nAdded the local platform's settings to {env_file}:\n")
    else:
        return
    print(f"  ARANGO_URL={LOCAL_URL}\n  ARANGO_USERNAME={LOCAL_USER}\n  ARANGO_PASSWORD={LOCAL_PASSWORD}\n"
          "  ARANGO_VERIFY_TLS=false")


def set_env_value(env_file, key, value):
    """Fill in KEY=value in .env: replace an empty `KEY=` line, or add the line."""
    lines = env_file.read_text().splitlines() if env_file.is_file() else []
    for i, line in enumerate(lines):
        if "=" in line and line.split("=", 1)[0].strip() == key and not line.split("=", 1)[1].split("#")[0].strip():
            lines[i] = f"{key}={value}"
            break
    else:
        lines.append(f"{key}={value}")
    env_file.write_text("\n".join(lines) + "\n")


def ask_missing_settings(env_file):
    """A convenience: ask for the settings step 1 onwards need, if .env doesn't have them yet."""
    missing = [key for key in ("OPENAI_API_KEY", "MY_EMAIL") if not os.environ.get(key, "").strip()]
    if not missing or not sys.stdin.isatty():
        return
    from getpass import getpass
    print(f"\nThe next steps also need these. Enter them here, or edit {env_file} later.")
    print("(Press Enter to skip.)")
    if "OPENAI_API_KEY" in missing:
        key = getpass("  your OpenAI API key (hidden): ").strip()
        if key:
            set_env_value(env_file, "OPENAI_API_KEY", key)
            print(f"  saved OPENAI_API_KEY ({key[:3]}...{key[-4:]})")
    if "MY_EMAIL" in missing:
        email = input("  your email, for the SEC (not Arango), to download filings: ").strip()
        if email and "@" not in email:
            print(f"  `{email}` is not an email address: not saved")
        elif email:
            set_env_value(env_file, "MY_EMAIL", email)
            print(f"  saved MY_EMAIL ({email})")


def find_env_file():
    """The nearest .env (this folder or any above); demos/autograph/.env if there is none yet."""
    here = Path(__file__).resolve().parent
    for folder in (here, *here.parents):
        if (folder / ".env").is_file():
            return folder / ".env"
    return here.parent / ".env"  # demos/autograph/.env, shared by every step


def save_env():
    """Right after an install: save the installer's default settings to .env."""
    save_local_env(find_env_file())


def verify():
    env_file = find_env_file()
    if env_file.is_file():
        load_dotenv(env_file)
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
        hint = ("        Something answers on that port, but not over HTTPS: probably another ArangoDB\n"
                "        (e.g. a plain Docker container), not this platform. Check: lsof -i:8529\n"
                if "SSL" in str(exc) else "")
        sys.exit(f"  FAIL  no database at {url}: {exc}\n{hint}"
                 "        For a local install, is the port-forward running? Restart it with:\n"
                 "        source _run.sh port-forward")
    try:
        ai = ArangoAIClient(base_url=url, username=user, password=password, verify=verify_tls)
        ai.communication.send_request("get", "/_platform/acp/v1/secrets")
        print("  ok    the AI Suite control plane is answering")
    except Exception as exc:
        sys.exit(f"  FAIL  the database answers but the AI Suite does not: {exc}")
    if url == LOCAL_URL:
        save_local_env(env_file)
    ask_missing_settings(env_file)
    print("\nReady for step 1.")


if __name__ == "__main__":
    {"check": check, "save-env": save_env, "verify": verify}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: sys.exit(__doc__))()
