"""
Step 6: remove everything this demo created, so nothing keeps running (or costing).

    python main.py           show what would be removed, then ask before deleting
    python main.py --yes     delete without asking

It works in the reverse order of creation, and is safe to run more than once:
  1. undeploy the retriever and AutoGraph services (their pods stop),
  2. delete the AI Suite project record,
  3. unlock and delete the uploaded files in the File Manager (they live outside
     the database, so dropping the database alone would leave them behind),
  4. drop the database: every collection, graph, the Tools and FinancialFacts of
     step 5, and the query logs go with it,
  5. delete the secret profile holding the OpenAI key.

If you installed the local platform in step 0 (the kind cluster `arango-platform`)
and .env points at it, it offers to delete the whole platform instead: that removes
all of the above with it, and stops the port-forward.

Otherwise it does not touch anything else on the deployment, or the files on your machine.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

from arango_ai_sdk.exceptions import ProjectNotFoundError

# The settings and helpers shared by every step are in demo_shared_tools.py,
# in the folder above this one.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from demo_shared_tools import (
    CATEGORY,
    DB_NAME,
    PROJECT_NAME,
    SECRET_PROFILE_NAME,
    check_settings,
    connect_ai,
    connect_db,
    find_secret_profile,
    load_env,
    tls_verify,
)


# =============================================================================
# Settings for this step
# =============================================================================
#
# DB_NAME, PROJECT_NAME, the models etc. are shared by every step:
# see demo_shared_tools.py.

# The kind cluster step 0's installer creates.
LOCAL_CLUSTER = "arango-platform"

# The port-forward step 0 starts (we stop it before deleting the cluster).
PORT_FORWARD = "kubectl port-forward -n arango service/deployment-ea 8529:8529"


# =============================================================================
# The local platform from step 0 (a kind cluster)
# =============================================================================

def local_platform_exists():
    """
    True if step 0's kind cluster is on this machine, and .env points at it
    (or at nothing).
    """
    url = os.environ.get("ARANGO_URL", "")

    # Is the `kind` tool installed at all?
    kind_installed = shutil.which("kind")

    # Does .env point at some other (remote) deployment?
    points_elsewhere = url and not any(h in url for h in ("127.0.0.1", "localhost"))

    if not kind_installed or points_elsewhere:
        return False

    # Ask kind which clusters exist, and look for ours.
    clusters = subprocess.run(
        ["kind", "get", "clusters"],
        capture_output=True,
        text=True,
    ).stdout.split()

    return LOCAL_CLUSTER in clusters


def delete_local_platform():
    """
    Delete step 0's whole local platform: everything the demo made goes with it.
    """
    # Stop the port-forward first, so it doesn't hang on to a dead cluster.
    subprocess.run(["pkill", "-f", PORT_FORWARD], capture_output=True)
    print("- stopped the port-forward")

    # Deleting the cluster removes the database, services, files and secrets in one go.
    print(f"- deleting the kind cluster `{LOCAL_CLUSTER}` (about a minute) ...")
    subprocess.run(
        ["kind", "delete", "cluster", "--name", LOCAL_CLUSTER],
        check=True,
    )

    print("Clean: the local platform is gone. To install it again, go back to step 0.")


# =============================================================================
# Main
# =============================================================================

def main():
    # --- Load settings ---------------------------------------------------------
    # Not checked yet: deleting the local platform doesn't need them.
    load_env()

    # --- Local platform? Offer to delete all of it -----------------------------
    if local_platform_exists():
        print(f"This machine runs the local platform from step 0 (kind cluster `{LOCAL_CLUSTER}`).")

        # `--yes` answers for us; otherwise ask.
        if "--yes" in sys.argv:
            answer = "y"
        else:
            answer = input(
                "Delete the whole local platform? Everything the demo created goes with it. [y/N] "
            ).strip().lower()

        if answer in ("y", "yes"):
            delete_local_platform()
            return

        print("Keeping the platform. Removing only what the demo created:\n")

    # --- Connect ---------------------------------------------------------------
    check_settings()
    verify = tls_verify()

    # Shown in the summary below.
    url = os.environ["ARANGO_URL"]

    # Only the `_system` database can drop other databases.
    sys_db = connect_db(verify, "_system")

    # Secret profiles belong to the whole platform, not to a database: use a client on _system.
    system_ai = connect_ai(verify, db_name=None)

    # --- Show what exists, and confirm -----------------------------------------
    profile = find_secret_profile(system_ai)
    has_db = sys_db.has_database(DB_NAME)

    print(f"On {url}:")
    print(f"  database `{DB_NAME}`: {'exists' if has_db else 'not found'}")
    print(f"  secret profile `{SECRET_PROFILE_NAME}`: {'exists' if profile else 'not found'}")

    if not has_db and not profile:
        print("Nothing to remove.")
        return

    if "--yes" not in sys.argv:
        answer = input("Delete them, with the project and its services? [y/N] ").strip().lower()

        if answer not in ("y", "yes"):
            sys.exit("Nothing deleted.")

    # --- Delete, in the reverse order of creation ------------------------------
    if has_db:
        # A client bound to our database, for the project and its files.
        ai = connect_ai(verify)

        try:
            project = ai.project.get(project_name=PROJECT_NAME)
        except ProjectNotFoundError:
            project = None

        if project:
            # 1. Services first: they hold pods and keep working on the data.
            for retriever in project.autorag.list():
                retriever.undeploy()
                print(f"- undeployed retriever `{retriever.service_id}`")

            if project.autograph.is_deployed:
                project.autograph.undeploy()
                print("- undeployed AutoGraph")

            # 2. The project record lives in the control plane (ACP).
            #    No SDK call yet: REST.
            ai.communication.send_request(
                "delete",
                f"/_platform/acp/v1/project/{DB_NAME}/{PROJECT_NAME}",
            )
            print(f"- deleted project `{PROJECT_NAME}`")

        # 3. Uploaded files live in the File Manager, NOT in the database:
        #    dropping the database would leave them behind, and a new project
        #    with the same name and category would pick them up again.
        #
        #    AutoGraph locks every file that is part of a built corpus, so
        #    unlock the scope first, then delete it. (No SDK calls yet: REST.)
        files_api = f"/_platform/filemanager/_db/{DB_NAME}/rag-input"
        scope = {"scope": [PROJECT_NAME, CATEGORY]}

        # Unlock ...
        ai.communication.send_request(
            "post",
            f"{files_api}/safe-to-delete-scope",
            data={**scope, "safe_to_delete": True},
        )

        # ... then delete.
        result = ai.communication.send_request(
            "post",
            f"{files_api}/delete-scope",
            data=scope,
        )
        print(f"- deleted {result.get('deleted_count', 0)} uploaded files in [{PROJECT_NAME}, {CATEGORY}]")

        # Some files may still be locked (or fail): a second run picks them up.
        if result.get("locked_count") or result.get("failed"):
            print(
                f"  ! {result.get('locked_count', 0)} still locked, "
                f"{len(result.get('failed', []))} failed: "
                "run this step again"
            )

        ai.close()

        # 4. Dropping the database removes every collection and graph in it.
        sys_db.delete_database(DB_NAME)
        print(f"- dropped database `{DB_NAME}`")

    # 5. The secret profile (the stored OpenAI key).
    if profile:
        system_ai.communication.send_request(
            "delete",
            f"/_platform/acp/v1/secrets/{profile['profileId']}",
        )
        print(f"- deleted secret profile `{SECRET_PROFILE_NAME}`")

    system_ai.close()

    print("Clean. To build it all again, start over at step 2.")


if __name__ == "__main__":
    main()
