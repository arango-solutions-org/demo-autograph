"""
Step 6: remove everything this demo created, so nothing keeps running (or costing).

    python main.py                ask both questions below
    python main.py --remove_all   answer yes to both, without asking

  1. Delete all graphs / data?  [Y/n]   In reverse order of creation: undeploy the retriever and
     AutoGraph services, delete the AI Suite project, delete the uploaded files (they live outside
     the database), drop the database, delete the secret profile holding the OpenAI key.
  2. Delete the whole local platform?  [y/N]   Only if step 0's kind cluster `arango-platform` is here.
     Deleting the cluster removes everything on it, so then step 1's deletions are skipped.
"""
import sys, shutil, subprocess, fupi
from demo_shared_tools import *  # DB_NAME, PROJECT_NAME, CATEGORY, URL, connect_db/ai, find_secret_profile ...


def confirm(question, default):
    """Ask a yes/no question; Enter takes the default, --remove_all says yes."""
    if "--remove_all" in sys.argv:
        return True
    answer = input(f"{question} {'[Y/n]' if default else '[y/N]'} ").strip().lower()
    return answer in ("y", "yes") if answer else default


# What exists?
sys_db = connect_db("_system")        # only `_system` can drop databases
system_ai = connect_ai("_system")     # secret profiles belong to the whole platform, not one database
profile = find_secret_profile(system_ai)
has_db = sys_db.has_database(DB_NAME)
local = "127.0.0.1" in URL and shutil.which("kind") and "arango-platform" in subprocess.run(
    ["kind", "get", "clusters"], capture_output=True, text=True).stdout.split()  # step 0's local platform?
print(f"On {URL}: database `{DB_NAME}` {'exists' if has_db else 'not found'}, "
      f"secret profile `{SECRET_PROFILE_NAME}` {'exists' if profile else 'not found'}")

# Ask both questions first, then act
delete_data = (has_db or profile) and confirm("Delete all graphs / data from the arango-platform?", default=True)
delete_cluster = local and confirm("Delete the whole local platform (kind cluster `arango-platform`)?", default=False)


if delete_cluster:  # removes everything on it: no need to delete the data first
    subprocess.run(["pkill", "-f", "kubectl port-forward -n arango service/deployment-ea 8529:8529"])  # stop the port-forward
    subprocess.run(["kind", "delete", "cluster", "--name", "arango-platform"])
    print("Platform gone. To install it again, go back to step 0.")

elif delete_data:
    if has_db:
        ai = connect_ai()
        project = ai.project.get(project_name=PROJECT_NAME)

        for retriever in project.autorag.list():                 # services first: they hold pods
            retriever.undeploy()
        if project.autograph.is_deployed:
            project.autograph.undeploy()
        print("- undeployed the services")

        ai.communication.send_request("delete", f"/_platform/acp/v1/project/{DB_NAME}/{PROJECT_NAME}")  # no SDK call yet: REST
        print(f"- deleted project `{PROJECT_NAME}`")

        # Uploaded files live in the File Manager, not the database. AutoGraph locks them: unlock, then delete.
        files_api, scope = f"/_platform/filemanager/_db/{DB_NAME}/rag-input", {"scope": [PROJECT_NAME, CATEGORY]}
        ai.communication.send_request("post", f"{files_api}/safe-to-delete-scope", data={**scope, "safe_to_delete": True})
        result = ai.communication.send_request("post", f"{files_api}/delete-scope", data=scope)
        print(f"- deleted {result.get('deleted_count', 0)} uploaded files")

        sys_db.delete_database(DB_NAME)                           # every collection and graph goes with it
        print(f"- dropped database `{DB_NAME}`")

    if profile:                                                   # the stored OpenAI key
        system_ai.communication.send_request("delete", f"/_platform/acp/v1/secrets/{profile['profileId']}")
        print(f"- deleted secret profile `{SECRET_PROFILE_NAME}`")
    print("Data clean. To build it all again, start over at step 2.")

else:
    print("Nothing deleted.")
