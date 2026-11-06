#!/usr/bin/env bash
# Usage:  source _run.sh     (leaves you in the activated venv)


# Error out if executed instead of sourced (bash or zsh)
if { [ -n "$BASH_VERSION" ] && [ "${BASH_SOURCE[0]}" = "$0" ]; } || \
    { [ -n "$ZSH_VERSION" ] && [[ "$ZSH_EVAL_CONTEXT" != *:file* ]]; }; then
echo "❌ Run with:  source _run.sh   (otherwise the venv won't stay active)" >&2
exit 1
fi


# The venv shared by every step: demos/autograph/venv
python3 --version # should be at least 3.14
[ -d ../venv ] || python3 -m venv ../venv || return 1
source ../venv/bin/activate || return 1  # On Windows: ..\venv\Scripts\activate

# Install the demo's requirements (../requirements.txt), but only when that file has changed.
marker="../venv/.installed-requirements"
if [ "$(cat "$marker" 2>/dev/null)" != "$(cksum < ../requirements.txt)" ]; then
  echo "installing requirements..." >&2
  pip install -q --upgrade pip >&2 && pip install -q -r ../requirements.txt >&2 || return 1
  cksum < ../requirements.txt > "$marker"
fi


# start the demo
python3 main.py "$@"   # e.g.  source _run.sh years=2023,2024