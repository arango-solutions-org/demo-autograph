#!/usr/bin/env bash
# Usage:  source _run.sh     (leaves you in the activated venv)


# Error out if executed instead of sourced (bash or zsh)
if { [ -n "$BASH_VERSION" ] && [ "${BASH_SOURCE[0]}" = "$0" ]; } || \
    { [ -n "$ZSH_VERSION" ] && [[ "$ZSH_EVAL_CONTEXT" != *:file* ]]; }; then
echo "❌ Run with:  source _run.sh   (otherwise the venv won't stay active)" >&2
exit 1
fi


# setup python 
python3 --version # should be at least 3.14
python3 -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
. venv/bin/activate || return 1
pip3 install --upgrade pip
pip3 install -r requirements.txt


# start the demo
python3 main.py "$@"   # e.g.  source _run.sh years=2023,2024