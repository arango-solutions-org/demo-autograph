#!/usr/bin/env bash
# Step 3: build the knowledge graph, then explore it.
#
# Usage (from this folder):
#   source _run.sh            import (or check) the knowledge graph, then explore it
#   source _run.sh explore    only explore it
#   source _run.sh cancel     stop an import that is running on the platform
#
# "source" (not "bash") leaves you in the activated venv afterwards.

# Error out if executed instead of sourced (bash or zsh)
if { [ -n "$BASH_VERSION" ] && [ "${BASH_SOURCE[0]}" = "$0" ]; } || \
   { [ -n "$ZSH_VERSION" ] && [[ "$ZSH_EVAL_CONTEXT" != *:file* ]]; }; then
  echo "❌ Run with:  source _run.sh" >&2
  exit 1
fi
if [ ! -f main.py ] || [ ! -f ../requirements.txt ]; then
  echo "❌ cd into this step's folder first:  cd demos/autograph/3_knowledge_graph" >&2
  return 1
fi

# One virtual environment shared by every step: demos/autograph/venv
[ -d ../venv ] || python3 -m venv ../venv || return 1
source ../venv/bin/activate || return 1

# Install the demo's requirements (../requirements.txt), but only when that file has changed.
marker="../venv/.installed-requirements"
if [ "$(cat "$marker" 2>/dev/null)" != "$(cksum < ../requirements.txt)" ]; then
  echo "installing requirements..." >&2
  pip install -q --upgrade pip >&2 && pip install -q -r ../requirements.txt >&2 || return 1
  cksum < ../requirements.txt > "$marker"
fi

python main.py "$@"
