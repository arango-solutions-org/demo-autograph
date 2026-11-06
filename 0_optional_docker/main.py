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

# The settings and helpers shared by every step are in demo_shared_tools.py,
# in the folder above this one.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from demo_shared_tools import find_env_file, load_env


# =============================================================================
# Settings
# =============================================================================

# What Arango's quick-start guide asks for (docs.arango.ai/get-started/).

# CPUs Docker must be allowed to use.
MIN_DOCKER_CPUS = 4

# Memory Docker must be allowed to use.
MIN_DOCKER_MEMORY_GB = 8

# Free disk space, mostly for container images.
MIN_FREE_DISK_GB = 50

# The installer's defaults: where the local platform answers, and how to sign in.
LOCAL_URL = "https://127.0.0.1:8529"
LOCAL_USER = "root"
LOCAL_PASSWORD = "test"


# =============================================================================
# Helpers
# =============================================================================

def run(*command):
    """
    Run a command.

    Returns its output, or None if it fails or isn't installed.
    """
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        ).stdout.strip()

    except (OSError, subprocess.SubprocessError):
        return None


# =============================================================================
# `check`: can this machine run the platform locally?
# =============================================================================

def check():
    # Every failed check is collected here; we stop at the end if there are any.
    problems = []

    def report(ok, message):
        """Print one check's result, and remember it if it failed."""
        print(f"  {'ok  ' if ok else 'FAIL'}  {message}")

        if not ok:
            problems.append(message)

    print(f"Checking this machine ({platform.system()} {platform.machine()}):")

    # -------------------------------------------------------------------------
    # Docker: installed, running, and given enough CPUs and memory
    # -------------------------------------------------------------------------
    report(shutil.which("docker") is not None, "Docker is installed")

    # Ask Docker how many CPUs and how much memory (in bytes) it may use.
    info = run("docker", "info", "--format", "{{.NCPU}} {{.MemTotal}}")
    report(info is not None, "Docker is running")

    if info:
        cpus, memory = info.split()

        report(
            int(cpus) >= MIN_DOCKER_CPUS,
            f"Docker has {cpus} CPUs (needs {MIN_DOCKER_CPUS}+)",
        )

        # Allow a little slack: Docker reports slightly less than what was configured.
        gb = int(memory) / 1024**3
        report(
            gb >= MIN_DOCKER_MEMORY_GB - 0.5,
            f"Docker has {gb:.1f} GB of memory (needs {MIN_DOCKER_MEMORY_GB}+)",
        )

    # -------------------------------------------------------------------------
    # Disk space
    # -------------------------------------------------------------------------
    free_gb = shutil.disk_usage(Path.home()).free / 1024**3
    report(
        free_gb >= MIN_FREE_DISK_GB,
        f"{free_gb:.0f} GB of free disk (needs {MIN_FREE_DISK_GB}+, mostly container images)",
    )

    # -------------------------------------------------------------------------
    # Port 8529
    # -------------------------------------------------------------------------
    # The installer needs 127.0.0.1:8529 free for its port-forward
    # (another ArangoDB often holds it).
    with socket.socket() as sock:
        port_busy = sock.connect_ex(("127.0.0.1", 8529)) == 0

    # If it's busy, see whether a Docker container holds it.
    if port_busy:
        holder = run(
            "docker", "ps",
            "--filter", "publish=8529",
            "--format", "{{.Names}} ({{.Image}})",
        )
    else:
        holder = ""

    if not port_busy:
        port_message = "port 8529 is free"

    else:
        # Say who holds the port, and how to free it.
        if holder:
            held_by = ' by Docker container ' + holder
        else:
            held_by = ''

        if holder:
            how_to_free = 'docker stop ' + holder.split()[0]
        else:
            how_to_free = 'see lsof -i:8529'

        port_message = f"port 8529 is in use{held_by}: {how_to_free}"

    report(not port_busy, port_message)

    # -------------------------------------------------------------------------
    # Kubernetes tools (only informational: the installer adds missing ones)
    # -------------------------------------------------------------------------
    for tool in ("kubectl", "helm", "kind"):
        print(
            f"  {'ok  ' if shutil.which(tool) else 'info'}  {tool}: "
            f"{'installed' if shutil.which(tool) else 'missing (the installer adds it, with Homebrew on macOS)'}"
        )

    # The installer installs into whatever cluster kubectl points at, if one answers.
    context = run("kubectl", "config", "current-context")

    if context and run("kubectl", "cluster-info") is not None:
        print(
            f"  NOTE  kubectl points at a running cluster, `{context}`: the installer will install INTO it.\n"
            "        Switch context first if that is not what you want. With no reachable cluster it creates\n"
            "        a new kind cluster called `arango-platform`."
        )
    else:
        print("  ok    no reachable Kubernetes cluster: the installer will create a kind cluster `arango-platform`")

    # -------------------------------------------------------------------------
    # Verdict
    # -------------------------------------------------------------------------
    if problems:
        sys.exit(
            f"\n{len(problems)} problem(s). Fix them before installing "
            "(each line says how; for Docker limits: Docker Desktop -> Settings -> Resources)."
        )

    print("\nThis machine can run the platform locally.")


# =============================================================================
# `save-env`: write the local platform's settings to .env
# =============================================================================

# The settings of the local platform the installer just created.
LOCAL_ENV = f"""# Written by step 0 for the local platform it installed.
ARANGO_URL={LOCAL_URL}
ARANGO_USERNAME={LOCAL_USER}
ARANGO_PASSWORD={LOCAL_PASSWORD}

# The local platform uses a self-signed certificate.
ARANGO_VERIFY_TLS=false
"""

# Placeholders for the settings the user still has to fill in (new .env only).
TODO_ENV = """
# Fill these in before step 1:
# your OpenAI API key (AutoGraph and the retrievers call OpenAI with it)
OPENAI_API_KEY=

# your email, for the SEC (not Arango): needed to download filings
MY_EMAIL=
"""


def save_local_env(env_file):
    """
    Save the local platform's settings to .env.

    Writes a new file, or adds them to an existing one that doesn't have them.
    """
    if not env_file.is_file():
        # No .env yet: write the local settings plus the to-do placeholders.
        env_file.write_text(LOCAL_ENV + TODO_ENV)
        print(f"\nSaved the local platform's settings to {env_file}:\n")

    elif "ARANGO_URL" not in env_file.read_text():
        # A .env without database settings: append ours.
        with env_file.open("a") as f:
            f.write("\n" + LOCAL_ENV)

        print(f"\nAdded the local platform's settings to {env_file}:\n")

    else:
        # The .env already points at a platform: leave it alone.
        return

    # Show what was saved.
    print(
        f"  ARANGO_URL={LOCAL_URL}\n"
        f"  ARANGO_USERNAME={LOCAL_USER}\n"
        f"  ARANGO_PASSWORD={LOCAL_PASSWORD}\n"
        "  ARANGO_VERIFY_TLS=false"
    )


def set_env_value(env_file, key, value):
    """
    Fill in KEY=value in .env.

    Replaces an empty `KEY=` line, or adds the line.
    """
    if env_file.is_file():
        lines = env_file.read_text().splitlines()
    else:
        lines = []

    for i, line in enumerate(lines):
        # Is this a `KEY=` line with no value (ignoring any trailing # comment)?
        if (
            "=" in line
            and line.split("=", 1)[0].strip() == key
            and not line.split("=", 1)[1].split("#")[0].strip()
        ):
            lines[i] = f"{key}={value}"
            break

    else:
        # No empty `KEY=` line found: add one.
        lines.append(f"{key}={value}")

    env_file.write_text("\n".join(lines) + "\n")


def ask_missing_settings(env_file):
    """
    A convenience: ask for the settings step 1 onwards need,
    if .env doesn't have them yet.
    """
    missing = [
        key
        for key in ("OPENAI_API_KEY", "MY_EMAIL")
        if not os.environ.get(key, "").strip()
    ]

    # Nothing to ask, or nobody at the keyboard to ask (e.g. a script).
    if not missing or not sys.stdin.isatty():
        return

    from getpass import getpass

    print(f"\nThe next steps also need these. Enter them here, or edit {env_file} later.")
    print("(Press Enter to skip.)")

    # The OpenAI key, typed without echoing it to the screen.
    if "OPENAI_API_KEY" in missing:
        key = getpass("  your OpenAI API key (hidden): ").strip()

        if key:
            set_env_value(env_file, "OPENAI_API_KEY", key)
            print(f"  saved OPENAI_API_KEY ({key[:3]}...{key[-4:]})")

    # The email the SEC asks for when downloading filings.
    if "MY_EMAIL" in missing:
        email = input("  your email, for the SEC (not Arango), to download filings: ").strip()

        if email and "@" not in email:
            print(f"  `{email}` is not an email address: not saved")

        elif email:
            set_env_value(env_file, "MY_EMAIL", email)
            print(f"  saved MY_EMAIL ({email})")


def save_env():
    """Right after an install: save the installer's default settings to .env."""
    save_local_env(find_env_file())


# =============================================================================
# `verify`: is a platform answering at ARANGO_URL?
# =============================================================================

def verify():
    # -------------------------------------------------------------------------
    # Settings: from .env, falling back to the installer's defaults
    # -------------------------------------------------------------------------
    env_file = find_env_file()
    load_env()

    url = os.environ.get("ARANGO_URL", LOCAL_URL)
    user = os.environ.get("ARANGO_USERNAME", LOCAL_USER)
    password = os.environ.get("ARANGO_PASSWORD", LOCAL_PASSWORD)

    # A local platform uses a self-signed certificate, so by default
    # we skip TLS verification for it (and only for it).
    if "127.0.0.1" in url:
        verify_tls_default = "false"
    else:
        verify_tls_default = "true"

    verify_tls = os.environ.get("ARANGO_VERIFY_TLS", verify_tls_default).lower() != "false"

    # Without verification, silence the warning printed on every request.
    if not verify_tls:
        import urllib3
        urllib3.disable_warnings()

    from arango import ArangoClient
    from arango_ai_sdk import ArangoAIClient

    # -------------------------------------------------------------------------
    # 1. Is the database answering?
    # -------------------------------------------------------------------------
    print(f"Connecting to {url} as {user} ...")

    try:
        version = ArangoClient(
            hosts=url,
            verify_override=verify_tls,
        ).db(
            "_system",
            username=user,
            password=password,
        ).version()

        print(f"  ok    ArangoDB {version} is answering")

    except Exception as exc:
        # An SSL error usually means something else holds the port.
        if "SSL" in str(exc):
            hint = (
                "        Something answers on that port, but not over HTTPS: probably another ArangoDB\n"
                "        (e.g. a plain Docker container), not this platform. Check: lsof -i:8529\n"
            )
        else:
            hint = ""

        sys.exit(
            f"  FAIL  no database at {url}: {exc}\n{hint}"
            "        For a local install, is the port-forward running? Restart it with:\n"
            "        source _run.sh port-forward"
        )

    # -------------------------------------------------------------------------
    # 2. Is the AI Suite control plane answering?
    # -------------------------------------------------------------------------
    try:
        ai = ArangoAIClient(
            base_url=url,
            username=user,
            password=password,
            verify=verify_tls,
        )

        # Any cheap read will do: list the secret profiles.
        ai.communication.send_request("get", "/_platform/acp/v1/secrets")

        print("  ok    the AI Suite control plane is answering")

    except Exception as exc:
        sys.exit(f"  FAIL  the database answers but the AI Suite does not: {exc}")

    # -------------------------------------------------------------------------
    # 3. Save the settings for the next steps
    # -------------------------------------------------------------------------
    if url == LOCAL_URL:
        save_local_env(env_file)

    ask_missing_settings(env_file)

    print("\nReady for step 1.")


# =============================================================================
# Main: run the command named on the command line
# =============================================================================

if __name__ == "__main__":
    commands = {
        "check": check,
        "save-env": save_env,
        "verify": verify,
    }

    if len(sys.argv) > 1:
        command_name = sys.argv[1]
    else:
        command_name = ""

    # An unknown or missing command prints the usage (this file's docstring).
    command = commands.get(command_name, lambda: sys.exit(__doc__))
    command()
