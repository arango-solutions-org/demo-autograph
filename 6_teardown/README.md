# Step 6: tear it all down

**Goal:** remove everything the demo created, so no service keeps running and nothing is left behind.

```bash
cd demos/autograph/6_teardown
source _run.sh            # shows what exists, then asks before deleting
source _run.sh --yes      # no question
```

Real output:

```text
On https://<your-deployment>:8529:
  database `sec_filings_py`: exists
  secret profile `SEC10K_py-openai`: exists
- undeployed retriever `arangodb-graphrag-retriever-...`
- undeployed AutoGraph
- deleted project `SEC10K_py`
- deleted 7 uploaded files in [SEC10K_py, annual_reports]
- dropped database `sec_filings_py`
- deleted secret profile `SEC10K_py-openai`
Clean. To build it all again, start over at step 2.
```

## What gets removed, and why in this order

The demo created things in five different places (see [What runs where](../README.md#what-runs-where)). The teardown removes them in reverse order of creation:

| # | What | Where it lives | Why this order |
|---|---|---|---|
| 1 | the retriever and AutoGraph **services** | pods in the cluster | Services use the data. Stop them before deleting it, and stop paying for their resources. |
| 2 | the **project** record | the control plane | The project points at the services and files. |
| 3 | the uploaded **files** | the File Manager | See below: this is the one that's easy to miss. |
| 4 | the **database** | ArangoDB | Takes every collection with it: both graphs, `FinancialFacts`, `Tools`, the query log. |
| 5 | the **secret profile** (the OpenAI key) | the control plane, shared by all databases | Last, because the services needed it until they stopped. |

### The trap: files live outside the database

The uploaded files are not in the database. They're in the File Manager, so **dropping the database does not delete them**. Worse, AutoGraph *locks* every file once it's part of a built corpus (`safe_to_delete: false`), and a plain delete skips locked files without failing.

If they're left behind and you later create a project with the same name and category, AutoGraph finds the old files next to the new ones and builds them all. We hit exactly that while writing this demo: a rebuild showed 9 documents instead of 7, with two older reports that should have been deleted. The teardown therefore unlocks the scope first (`POST .../rag-input/safe-to-delete-scope`), then deletes it, and reports how many files were deleted or are still locked.

### Why REST calls?

The Python SDK can deploy and undeploy services, but it has no call yet to delete projects, files or secret profiles. `main.py` sends those requests to the platform's REST API through the SDK's signed-in connection (`ai.communication.send_request`), the same way earlier steps did for things the SDK doesn't cover.

## What it does not touch

- anything else on the deployment: other databases, projects and secret profiles,
- your local files: `../data/` and the `venv/` stay, so you can rebuild from step 2 without downloading again.

## A local platform from step 0

If you installed the platform in step 0, the teardown finds its kind cluster (when `.env` points at `127.0.0.1`) and asks first whether to delete the whole platform:

```text
This machine runs the local platform from step 0 (kind cluster `arango-platform`).
Delete the whole local platform? Everything the demo created goes with it. [y/N] y
- stopped the port-forward
- deleting the kind cluster `arango-platform` (about a minute) ...
Clean: the local platform is gone. To install it again, go back to step 0.
```

Answer `n` to keep the platform and remove only what the demo created, as above. `--yes` deletes the whole platform without asking.

## Start over

```bash
cd ../2_corpus_graph && source _run.sh
```

Each step checks what exists first, so you can also rebuild just part of it. For example, run steps 2 and 3 again after changing `ENTITY_TYPES`.
