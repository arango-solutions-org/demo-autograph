# Step 0 (optional): run the platform on your laptop

**Skip this step if you already have an Arango Contextual Data Platform with the AI Suite.** Just put its URL and credentials in `demos/autograph/.env` and go to [step 1](../1_example_data/).

Otherwise, Arango's official installer sets up a complete local platform in about 10 minutes, most of it spent downloading container images.

**First, get a license key for the free Developer Edition:** [arango.ai/arango-developer-edition](https://arango.ai/arango-developer-edition/) (name, work email, company; no credit card). It arrives by email.

```bash
cd demos/autograph/0_optional_docker
export ARANGO_LICENSE_KEY=...      # optional: otherwise _run.sh asks for it
source _run.sh
```

If the local platform is already installed (the kind cluster `arango-platform` exists), `_run.sh` skips the install: it saves `.env` if needed, offers the port-forward and runs `verify`. To reinstall from scratch, delete the platform with step 6 first.

Otherwise `_run.sh` does four things:

1. **Checks your machine** (`python main.py check`): Docker running with at least 4 CPUs and 8 GB of memory, 50 GB of free disk, and which Kubernetes cluster `kubectl` points at.
2. **Asks, then runs the installer** from `releases.license.arango.ai`. It's the same command as in Arango's [quick start](https://docs.arango.ai/get-started/). If `ARANGO_LICENSE_KEY` isn't set, it first points you to the free Developer Edition page and asks for your key.
3. **Asks `Start the port-forwarding now? [Y/n]`**, which is step 1 of the installer's "Next Steps". The port-forward runs in the background and makes the platform reachable at `https://127.0.0.1:8529`; `_run.sh` reports whether it started, its PID, how to stop it (`kill <pid>`) and start it again (`source _run.sh port-forward`), and the UI address, username and password.
4. **Verifies** that the database and the AI Suite answer (`python main.py verify`), and saves the local platform's settings to `demos/autograph/.env` if they aren't there yet. (The installer's defaults are saved straight after the install too, so the file exists even if you skip the port-forward.) At the end it asks for your `OPENAI_API_KEY` and `MY_EMAIL` if `.env` doesn't have them yet, and saves them there. Press Enter to skip and edit `.env` yourself instead.

## What you need

| | |
|---|---|
| **Docker** | Docker Desktop on macOS, Docker Engine on Linux. Give it at least 4 CPUs and 8 GB of memory (Docker Desktop → Settings → Resources). |
| **Disk** | 50 GB free. The images are large. |
| **License key** | Free, from the [Developer Edition page](https://arango.ai/arango-developer-edition/) (name, work email, company, country; no credit card). |
| **kubectl, helm, kind** | Installed by the installer if missing (with Homebrew on macOS). |

## What the installer builds

You don't need to know Kubernetes to use the platform, but it helps to know what's there:

- a **kind cluster** called `arango-platform`: a whole Kubernetes cluster running inside Docker containers on your laptop,
- a namespace `arango` holding everything below, with your license in a Kubernetes secret,
- the **ArangoDB Kubernetes Operator**, which creates and manages the database,
- **ArangoDB** in single-server mode,
- object storage for the File Manager,
- the platform itself: the control plane, the File Manager, the web UI, and what AutoGraph and the retrievers need. (The installer leaves out the GraphML, MLflow, Grafana and Prometheus components to save resources.)

The services the demo starts later (AutoGraph, the retriever) become more pods in the same namespace. To watch them appear:

```bash
kubectl get pods -n arango -w
```

## After installing

The web UI is at **https://127.0.0.1:8529/ui/**. Log in as `root` with password `test`, which are local-only defaults. Your browser will warn about the self-signed certificate, so accept it. For the same reason, the `.env` needs `ARANGO_VERIFY_TLS=false`. Step 0 writes these lines for you; add your OpenAI key and email:

```bash
ARANGO_URL=https://127.0.0.1:8529
ARANGO_USERNAME=root
ARANGO_PASSWORD=test
ARANGO_VERIFY_TLS=false
OPENAI_API_KEY=sk-...
MY_EMAIL=you@example.com   # for the SEC, not Arango (see the main README)
```

**The port-forward is what connects `127.0.0.1:8529` to the cluster.** `_run.sh` starts it in the background. It stops when you restart your laptop, and sometimes drops on its own. When the demo can't connect, restart it:

```bash
source _run.sh port-forward
```

To check again at any time: `source _run.sh verify`.

## Watch out

- **The installer installs into whatever cluster `kubectl` points at**, if that cluster answers. Only when nothing answers does it create the kind cluster. `main.py check` tells you which case you're in. Switch contexts first (`kubectl config use-context ...`) if the current one isn't meant for this.
- Run the installer with `bash`, even if your shell is zsh. `_run.sh` already does this.
- The installer writes a log to `~/.arango-install.log`. Look there first if something fails, then see Arango's [installation troubleshooting](https://docs.arango.ai/get-started/).

## Remove it

When you're done:

```bash
cd ../6_teardown && . ./_run.sh
```

It finds the local platform and offers to delete all of it (the kind cluster `arango-platform`, which takes everything the demo created with it), and stops the port-forward.

> We tested `check` and `verify` against a running local platform. We didn't re-run the installer itself, so follow Arango's quick-start page if its behaviour differs from the description here.
