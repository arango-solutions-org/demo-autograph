"""
Step 1 (setup): make sure demos/autograph/.env has the settings every step needs.

    python env_setup.py

- No .env yet: enter the settings here, or get a .env with empty values to fill in yourself.
- A .env with some values missing: asks for just those (press Enter to skip one).
- A value already set in your shell counts as set.

Standard library only, so it runs before anything is installed.
"""
import os
import sys
from getpass import getpass
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOCAL_URL = "https://127.0.0.1:8529"  # what step 0's local install answers on

# (key, question, hidden?, default)
SETTINGS = [
    ("ARANGO_URL", "Arango platform URL", False, LOCAL_URL),
    ("ARANGO_USERNAME", "Arango username", False, "root"),
    ("ARANGO_PASSWORD", "Arango password", True, None),
    ("OPENAI_API_KEY", "your OpenAI API key (AutoGraph and the retrievers call OpenAI with it)", True, None),
    ("MY_EMAIL", "your email, for the SEC (not Arango): needed to download filings", False, None),
]

TEMPLATE = """# Settings for the AutoGraph demo, shared by every step. Fill in each value.

# Your Arango Contextual Data Platform (step 0's local install: https://127.0.0.1:8529, root, test)
ARANGO_URL=
ARANGO_USERNAME=
ARANGO_PASSWORD=

# Only for a platform with a self-signed certificate, such as step 0's local install:
# ARANGO_VERIFY_TLS=false

# your OpenAI API key (AutoGraph and the retrievers call OpenAI with it)
OPENAI_API_KEY=

# your email, for the SEC (not Arango): needed to download filings
MY_EMAIL=
"""


def find_env_file():
    """The nearest .env (this folder or any above); demos/autograph/.env if there is none yet."""
    for folder in (HERE, *HERE.parents):
        if (folder / ".env").is_file():
            return folder / ".env"
    return HERE.parent / ".env"


def read_env(env_file):
    """{key: value} from a .env file (simple KEY=value lines; comments ignored)."""
    values = {}
    for line in env_file.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.split(" #")[0].strip().strip("\"'")
    return values


def set_env_value(env_file, key, value):
    """Fill in KEY=value: replace an empty `KEY=` line, or add the line."""
    lines = env_file.read_text().splitlines() if env_file.is_file() else []
    for i, line in enumerate(lines):
        name, _, current = line.partition("=")
        empty = line.startswith(f"{key}=") and not current.split("#")[0].strip()
        commented_out = name.lstrip("# ").strip() == key and line.lstrip().startswith("#")
        if empty or commented_out:
            lines[i] = f"{key}={value}"
            break
    else:
        lines.append(f"{key}={value}")
    env_file.write_text("\n".join(lines) + "\n")


def ask(key, question, hidden, default, settings):
    """Ask for one setting; '' when skipped."""
    if key == "ARANGO_PASSWORD" and settings.get("ARANGO_URL") == LOCAL_URL:
        default = "test"  # the local install's default
    prompt = f"  {question}{f' [{default}]' if default else ''}: "
    while True:
        value = (getpass(prompt) if hidden else input(prompt)).strip() or (default or "")
        if key == "MY_EMAIL" and value and "@" not in value:
            print(f"    `{value}` is not an email address, try again (or press Enter to skip)")
            continue
        return value


def main():
    env_file = find_env_file()
    interactive = sys.stdin.isatty()

    if not env_file.is_file():
        print(f"No .env file yet. The demo keeps its settings in {env_file}.")
        if not interactive:
            env_file.write_text(TEMPLATE)
            sys.exit(f"Created it with empty values: fill them in, then run  source _run.sh  again.")
        print("  1) enter them here (recommended)\n  2) create the file with empty values, and edit it yourself")
        if input("Choose [1/2]: ").strip() == "2":
            env_file.write_text(TEMPLATE)
            sys.exit(f"\nCreated {env_file}. Fill in each value, then run  source _run.sh  again.")
        env_file.write_text(TEMPLATE)

    in_file = read_env(env_file)
    settings = {key: os.environ.get(key, "").strip() or in_file.get(key, "") for key, *_ in SETTINGS}
    missing = [s for s in SETTINGS if not settings[s[0]]]
    if not missing:
        return
    if not interactive:
        print(f"Missing in {env_file}: {', '.join(s[0] for s in missing)}. Fill them in before the steps that need them.")
        return

    print(f"\nThe demo needs these settings. Enter them here, or edit {env_file} later.")
    print("(Press Enter to skip one, or to take the [default].)")
    for key, question, hidden, default in missing:
        value = ask(key, question, hidden, default, settings)
        if not value:
            continue
        settings[key] = value
        set_env_value(env_file, key, value)
        shown = value if not hidden else f"{value[:3]}...{value[-4:]}" if len(value) >= 12 else "hidden"
        print(f"    saved {key} ({shown})")
        # A local platform uses a self-signed certificate: TLS checks must be off for it.
        if key == "ARANGO_URL" and any(h in value for h in ("127.0.0.1", "localhost")) \
                and "ARANGO_VERIFY_TLS" not in read_env(env_file):
            set_env_value(env_file, "ARANGO_VERIFY_TLS", "false")
            print("    saved ARANGO_VERIFY_TLS (false: a local platform uses a self-signed certificate)")

    still_missing = [key for key, *_ in SETTINGS if not settings[key]]
    if still_missing:
        print(f"\nStill missing: {', '.join(still_missing)}. Add them to {env_file} before the steps that need them.")
    if not settings["MY_EMAIL"]:
        sys.exit("Step 1 needs MY_EMAIL to download from the SEC. Add it, then run  source _run.sh  again.")


if __name__ == "__main__":
    main()
