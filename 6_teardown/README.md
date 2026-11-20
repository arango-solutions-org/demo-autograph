# Step 6: tear it all down

**Goal:** remove everything the demo created, so no service keeps running and nothing is left behind.

```bash
cd demos/autograph/6_teardown
source _run.sh            # shows what exists, then asks before each deletion
source _run.sh --remove_all   # no questions: delete everything, including a local platform
```

It asks both questions first, then deletes:

```text
On https://<your-deployment>:8529: database `demo_sec_filing` exists, 82 uploaded files, secret profile `openai_demo` exists
Delete all graphs / data from the arango-platform? [Y/n] y
Delete the whole local platform (kind cluster `arango-platform`)? [y/N] n
- undeployed the services
- deleted project `sec_filings`
- deleted 82 uploaded files in ['sec_filings', 'sec_filings']
- dropped database `demo_sec_filing`
- deleted secret profile `openai_demo`
Data clean. To build it all again, start over at step 2.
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

If they're left behind and you later create a project with the same name and category, AutoGraph finds the old files next to the new ones and builds them all. We hit exactly that while writing this demo: a rebuild showed 9 documents instead of 7, with two older reports that should have been deleted. The teardown therefore lists every uploaded file of the demo database, in any category and even after the database is gone. For each scope it unlocks the files (`POST .../rag-input/safe-to-delete-scope`), deletes them, and warns if any are still locked or failed.

### Why REST calls?

The Python SDK can deploy and undeploy services, but it has no call yet to delete projects, files or secret profiles. `main.py` sends those requests to the platform's REST API through the SDK's signed-in connection (`ai.communication.send_request`), the same way earlier steps did for things the SDK doesn't cover.

## What it does not touch

- anything else on the deployment: other databases, projects and secret profiles,
- your local files: `../data/` and the `venv/` stay, so you can rebuild from step 2 without downloading again.

## A local platform from step 0

If you installed the platform in step 0, the teardown finds its kind cluster (when `.env` points at `127.0.0.1`) and then asks a second question:

```text
Delete the whole local platform (kind cluster `arango-platform`)? [y/N] y
Platform gone. To install it again, go back to step 0.
```

The default is **no**, so pressing Enter keeps the platform running with an empty demo database, ready to rebuild from step 2. Answer `y` to delete the cluster (about a minute): that removes everything on it, so the data deletions from the first question are skipped. `--remove_all` answers yes to both without asking.

## Start over

```bash
cd ../1_example_data && source _run.sh      # then steps 2, 3, 4 and 5
```

Every run of the demo starts from this teardown, so each run is clean and predictable. To try a change, such as different `ENTITY_TYPES` or more `YEARS`, tear down, then run steps 1 to 5 again.
