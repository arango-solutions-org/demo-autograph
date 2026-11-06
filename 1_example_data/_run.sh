#!/usr/bin/env bash
# Step 1: download the fiscal-2025 10-Ks of the Magnificent 7 and inspect them.
#
# Usage (from this folder):
#   source _run.sh
#
# It first makes sure ../.env has the demo's settings (env_setup.py: asks for what's
# missing). The download itself is ../data/_run.sh (the 10-K downloader). This script
# runs it for fiscal year 2025, then runs main.py to show what was produced.

# Error out if executed instead of sourced (bash or zsh)
if { [ -n "$BASH_VERSION" ] && [ "${BASH_SOURCE[0]}" = "$0" ]; } || \
   { [ -n "$ZSH_VERSION" ] && [[ "$ZSH_EVAL_CONTEXT" != *:file* ]]; }; then
  echo "❌ Run with:  source _run.sh" >&2
  exit 1
fi
if [ ! -f main.py ] || [ ! -f ../data/_run.sh ]; then
  echo "❌ cd into this step's folder first:  cd demos/autograph/1_example_data" >&2
  return 1
fi

# The venv shared by every step: demos/autograph/venv
[ -d ../venv ] || python3 -m venv ../venv || return 1
source ../venv/bin/activate || return 1

# 1. Settings: create ../.env (or fill in what it's missing), asking you or letting you edit it.
python env_setup.py || return 1

# 2. Download and convert, in a subshell (it installs ../requirements.txt into the shared venv).
( cd ../data && source _run.sh years=2025 ) || return 1

# 3. Inspect the result.
python main.py "$@"
