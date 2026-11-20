"""
Step 6: remove everything this demo created, so nothing keeps running (or costing).

    python main.py                ask both questions below
    python main.py --remove_all   answer yes to both, without asking

  1. Delete all graphs / data?  [Y/n]   In reverse order of creation: undeploy the retriever and
     AutoGraph services, delete the AI Suite project, delete every uploaded file (they live outside
     the database, in any category), drop the database, delete the secret profile holding the OpenAI key.
  2. Delete the whole local platform?  [y/N]   Only if step 0's kind cluster `arango-platform` is here.
     Deleting the cluster removes everything on it, so then question 1's deletions are skipped.
"""
import sys, shutil, subprocess, fupi
from arango import ArangoClient
from arango_ai_sdk import ArangoAIClient
import setup as my  # demo settings, and your settings from .env


def confirm(question, default):
    """Ask a yes/no question; Enter takes the default, --remove_all says yes."""
    if "--remove_all" in sys.argv:
        return True
    answer = input(f"{question} {'[Y/n]' if default else '[y/N]'} ").strip().lower()
    return answer in ("y", "yes") if answer else default


# What exists?
sys_db = ArangoClient(hosts=my.ARANGO_URL, verify_override=my.VERIFY_TLS).db("_system", username=my.ARANGO_USERNAME, password=my.ARANGO_PASSWORD)  # only `_system` can drop databases
system_ai = ArangoAIClient(my.ARANGO_URL, my.ARANGO_USERNAME, my.ARANGO_PASSWORD, "_system", verify=my.VERIFY_TLS)  # secret profiles belong to the whole platform
profiles = system_ai.communication.send_request("get", "/_platform/acp/v1/secrets")["profiles"]  # no SDK call to list them yet: REST
profile = next((p for p in profiles if p["name"] == my.CDP_SECRET_NAME), None)
has_db = sys_db.has_database(my.ARANGO_DB_NAME)
files_api = f"/_platform/filemanager/_db/{my.ARANGO_DB_NAME}/rag-input"  # uploads are kept per database, but outside it
listing = system_ai.communication.send_request("get", files_api, params={"limit": "1000"})  # uploaded files, any scope
files, file_count = listing["files"], listing["total"]   # deleting a scope removes all its files, listed or not
local = "127.0.0.1" in my.ARANGO_URL and shutil.which("kind") and "arango-platform" in subprocess.run(
    ["kind", "get", "clusters"], capture_output=True, text=True).stdout.split()  # step 0's local platform?
print(f"On {my.ARANGO_URL}: database `{my.ARANGO_DB_NAME}` {'exists' if has_db else 'not found'}, {file_count} uploaded files, "
      f"secret profile `{my.CDP_SECRET_NAME}` {'exists' if profile else 'not found'}")

# Ask both questions first, then act
delete_data = (has_db or files or profile) and confirm("Delete all graphs / data from the arango-platform?", default=True)
delete_cluster = local and confirm("Delete the whole local platform (kind cluster `arango-platform`)?", default=False)


if delete_cluster:  # removes everything on it: no need to delete the data first
    subprocess.run(["pkill", "-f", "kubectl port-forward -n arango service/deployment-ea 8529:8529"])  # stop the port-forward
    subprocess.run(["kind", "delete", "cluster", "--name", "arango-platform"])
    print("Platform gone. To install it again, go back to step 0.")

elif delete_data:
    if has_db:
        ai = ArangoAIClient(my.ARANGO_URL, my.ARANGO_USERNAME, my.ARANGO_PASSWORD, my.ARANGO_DB_NAME, verify=my.VERIFY_TLS)
        project = ai.project.get(project_name=my.CDP_PROJECT_NAME)

        for retriever in project.autorag.list():                 # services first: they hold pods
            retriever.undeploy()
        if project.autograph.is_deployed:
            project.autograph.undeploy()
        print("- undeployed the services")

        ai.communication.send_request("delete", f"/_platform/acp/v1/project/{my.ARANGO_DB_NAME}/{my.CDP_PROJECT_NAME}")  # no SDK call yet: REST
        print(f"- deleted project `{my.CDP_PROJECT_NAME}`")

    # Uploaded files, in every scope (any category, even after the database is gone). Dropping the database
    # would leave them behind. AutoGraph locks the files it built from: unlock each scope, then delete it.
    for scope in {tuple(f["scope"]) for f in files}:
        system_ai.communication.send_request("post", f"{files_api}/safe-to-delete-scope", data={"scope": list(scope), "safe_to_delete": True})
        result = system_ai.communication.send_request("post", f"{files_api}/delete-scope", data={"scope": list(scope)})
        print(f"- deleted {result['deleted_count']} uploaded files in {list(scope)}")
        if result["locked_count"] or result["failed"]:
            print(f"  ! {result['locked_count']} still locked, {len(result['failed'])} failed: run this step again")

    if has_db:
        sys_db.delete_database(my.ARANGO_DB_NAME)                           # every collection and graph goes with it
        print(f"- dropped database `{my.ARANGO_DB_NAME}`")

    if profile:                                                   # the stored OpenAI key
        system_ai.communication.send_request("delete", f"/_platform/acp/v1/secrets/{profile['profileId']}")
        print(f"- deleted secret profile `{my.CDP_SECRET_NAME}`")
    print("Data clean. To build it all again, start over at step 2.")

else:
    print("Nothing deleted.")
