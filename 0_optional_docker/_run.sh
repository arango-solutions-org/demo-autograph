#!/usr/bin/env bash
# Step 0 (optional): install the Arango Contextual Data Platform on this machine.
#
# Usage (from this folder):
#   source _run.sh            check this machine, install (after asking), then verify
#   source _run.sh verify     only check that a platform is answering
#   source _run.sh port-forward   restart the background port-forward to https://127.0.0.1:8529
#
# Skip this step if you already have a platform with the AI Suite (AutoGraph).
# You need a license key for the FREE Developer Edition (no credit card):
#   https://arango.ai/arango-developer-edition/
# Tip: export ARANGO_LICENSE_KEY=... first, to keep the key out of your shell history.

# Error out if executed instead of sourced (bash or zsh)
if { [ -n "$BASH_VERSION" ] && [ "${BASH_SOURCE[0]}" = "$0" ]; } || \
   { [ -n "$ZSH_VERSION" ] && [[ "$ZSH_EVAL_CONTEXT" != *:file* ]]; }; then
  echo "❌ Run with:  source _run.sh" >&2
  exit 1
fi
if [ ! -f main.py ] || [ ! -f ../requirements.txt ]; then
  echo "❌ cd into this step's folder first:  cd demos/autograph/0_optional_docker" >&2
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

# The installer gives the File Parser worker a 512 MiB memory limit. That is too little to
# fully parse a 10-K: the worker is OOM-killed again and again, AutoGraph's strategizer
# waits 45 minutes for it, then proposes entity types from the cover pages alone.
# Raise the limit to 2 GiB on the ArangoPlatformService the operator builds the worker from
# (patching the Deployment directly would be undone by the operator).
raise_file_parser_memory() {
  kubectl -n arango patch arangoplatformservice arangodb-file-parser --type merge \
    -p '{"spec":{"values":{"workerDefault":{"resources":{"limits":{"memory":"2Gi"}}}}}}' >/dev/null \
    && echo "✅ File Parser worker memory limit set to 2Gi (the installer's 512Mi is too small for 10-Ks)" \
    || echo "⚠️  Could not raise the File Parser worker's memory limit; large files may stall AutoGraph." >&2
}

# Start the port-forward that makes the database reachable on https://127.0.0.1:8529,
# in the background (it keeps running after this script ends, until you close the
# terminal session, restart, or tear down in step 6).
start_port_forward() {
  pkill -f "kubectl port-forward -n arango service/deployment-ea 8529:8529" 2>/dev/null
  pf_pid=$( (nohup kubectl port-forward -n arango service/deployment-ea 8529:8529 \
             >/dev/null 2>&1 & echo $!) )
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    nc -z 127.0.0.1 8529 2>/dev/null && return 0
    sleep 1
  done
  echo "❌ The port-forward did not come up. Is the platform installed and running?" >&2
  echo "   Start it by hand to see why:" >&2
  echo "   kubectl port-forward -n arango service/deployment-ea 8529:8529" >&2
  return 1
}

# Offer to start the port-forward (step 1 of the installer's "Next Steps"), or report the one running.
# Returns 0 when it runs, 1 when it failed, 2 when you said no.
offer_port_forward() {
  pf_pid=$(pgrep -f "kubectl port-forward -n arango service/deployment-ea 8529:8529" | head -1)
  if [ -n "$pf_pid" ] && nc -z 127.0.0.1 8529 2>/dev/null; then
    echo ""
    echo "✅ port-forward already running in the background (pid $pf_pid): https://127.0.0.1:8529"
  else
    printf "\nStart the port-forwarding now? [Y/n] "
    read answer
    if [ "$answer" = "n" ] || [ "$answer" = "N" ]; then
      echo ""
      echo "Not started. Start it later (in the background) with:  source _run.sh port-forward"
      return 2
    fi
    start_port_forward || return 1
    echo ""
    echo "✅ port-forward running in the background (pid $pf_pid): https://127.0.0.1:8529"
  fi
  cat <<EOF
   UI: https://127.0.0.1:8529/ui/   Username: root   Password: test
   stop it:         kill $pf_pid
   start it again:  source _run.sh port-forward
   cleanup when done (deletes the whole local platform):  cd ../6_teardown && . ./_run.sh

EOF
}

# source _run.sh verify          check that a platform answers
# source _run.sh port-forward    restart the port-forward (after a reboot, or when it drops)
if [ "$1" = "port-forward" ]; then
  if start_port_forward; then
    echo "✅ port-forward running in the background (pid $pf_pid): https://127.0.0.1:8529"
    echo "   stop it:         kill $pf_pid"
    echo "   start it again:  source _run.sh port-forward"
  else
    return 1
  fi
  return
fi
if [ "$1" = "verify" ]; then
  python main.py verify
  return
fi

# Already installed? Then there is nothing to install: connect to it and check it.
if command -v kind >/dev/null && kind get clusters 2>/dev/null | grep -qx arango-platform; then
  echo "The local platform is already installed (kind cluster arango-platform)."
  echo "To reinstall it from scratch: cd ../6_teardown && . ./_run.sh  (answer y), then run this again."
  raise_file_parser_memory
  python main.py save-env
  offer_port_forward || return
  python main.py verify
  return
fi

# 1. Can this machine run it?
python main.py check || return 1

# 2. Install, with Arango's official script (about 10 minutes, mostly image downloads).
printf "\nInstall the Arango Contextual Data Platform locally now? [y/N] "
read answer
if [ "$answer" = "y" ] || [ "$answer" = "Y" ]; then
  # The installer needs a license key. The Developer Edition is free.
  license_key="${ARANGO_LICENSE_KEY:-}"
  if [ -z "$license_key" ]; then
    echo ""
    echo "The installer needs a license key. Get one for the FREE Developer Edition here"
    echo "(name, work email, company; no credit card). It arrives by email:"
    echo ""
    echo "    https://arango.ai/arango-developer-edition/"
    echo ""
    printf "Paste your license key (input is hidden): "
    stty -echo 2>/dev/null; read -r license_key; stty echo 2>/dev/null; echo ""
    if [ -z "$license_key" ]; then
      echo "❌ No license key. Get one at the link above, then run  source _run.sh  again." >&2
      return 1
    fi
  fi

  installer="$(mktemp)"
  curl --proto '=https' --tlsv1.2 -fsSL -o "$installer" \
    https://releases.license.arango.ai/releases/plg/install.sh || return 1
  # The key goes to the installer only, not into your shell. Log: ~/.arango-install.log
  ARANGO_LICENSE_KEY="$license_key" bash "$installer"
  # Not "status": zsh reserves that name (read-only), and assigning it aborts this script.
  installer_status=$?
  rm -f "$installer"
  unset license_key

  # Save the platform's settings (the installer's defaults) to ../.env, unless it has them
  # already. Done even if the installer failed, so .env is there when you re-run.
  python main.py save-env

  if [ $installer_status -ne 0 ]; then
    echo "❌ The installer stopped (see its message above). Fix that, then run  source _run.sh  again." >&2
    return 1
  fi

  raise_file_parser_memory

  # 3. The installer's "Next Steps" ask for a port-forward: offer to start it in the background.
  offer_port_forward || return
fi

# 4. Is it answering?
python main.py verify
