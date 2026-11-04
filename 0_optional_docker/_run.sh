#!/usr/bin/env bash
# Step 0 (optional): install the Arango Contextual Data Platform on this machine.
#
# Usage (from this folder):
#   source _run.sh            check this machine, install (after asking), then verify
#   source _run.sh verify     only check that a platform is answering
#
# Skip this step if you already have a platform with the AI Suite (AutoGraph).
# You need a free license key: https://arango.ai/ (Developer Edition, no credit card).
# Tip: export ARANGO_LICENSE_KEY=... first, to keep the key out of your shell history.

# Error out if executed instead of sourced (bash or zsh)
if { [ -n "$BASH_VERSION" ] && [ "${BASH_SOURCE[0]}" = "$0" ]; } || \
   { [ -n "$ZSH_VERSION" ] && [[ "$ZSH_EVAL_CONTEXT" != *:file* ]]; }; then
  echo "❌ Run with:  source _run.sh" >&2
  exit 1
fi
if [ ! -f main.py ] || [ ! -f requirements.txt ]; then
  echo "❌ cd into this step's folder first:  cd demos/autograph/0_optional_docker" >&2
  return 1
fi

# One virtual environment shared by every step: demos/autograph/venv
[ -d ../venv ] || python3 -m venv ../venv || return 1
source ../venv/bin/activate || return 1
marker="../venv/.installed-$(basename "$PWD")"
if [ "$(cat "$marker" 2>/dev/null)" != "$(cksum < requirements.txt)" ]; then
  echo "installing requirements..." >&2
  pip install -q --upgrade pip >&2 && pip install -q -r requirements.txt >&2 || return 1
  cksum < requirements.txt > "$marker"
fi

if [ "$1" = "verify" ]; then
  python main.py verify
  return
fi

# 1. Can this machine run it?
python main.py check || return 1

# 2. Install, with Arango's official script (about 10 minutes, mostly image downloads).
printf "\nInstall the Arango Contextual Data Platform locally now? [y/N] "
read answer
if [ "$answer" = "y" ] || [ "$answer" = "Y" ]; then
  installer="$(mktemp)"
  curl --proto '=https' --tlsv1.2 -fsSL -o "$installer" \
    https://releases.license.arango.ai/releases/plg/install.sh || return 1
  # The script asks for your license key unless ARANGO_LICENSE_KEY is set. Log: ~/.arango-install.log
  bash "$installer"
  rm -f "$installer"

  # 3. Make the database reachable on https://127.0.0.1:8529 (keep this running while you work).
  kubectl port-forward -n arango service/deployment-ea 8529:8529 >/dev/null 2>&1 &
  echo "port-forward running in the background (pid $!). Restart it if it drops:"
  echo "  kubectl port-forward -n arango service/deployment-ea 8529:8529"
  sleep 3
fi

# 4. Is it answering?
python main.py verify
