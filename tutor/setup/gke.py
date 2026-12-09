# Copyright 2026 The Agent Substrate Authors
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


"""A new GKE cluster with Substrate on it, or a cluster the learner already has.

The official GKE installer is an interactive terminal program. This module
runs the two commands that installer runs underneath: `setup-gcp bootstrap`
from ai-on-gke/substrate-gke, which creates the cloud resources, and
Substrate's own `ate-setup deploy ate-system`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from .. import config
from ..config import Settings
from ..environment import command_env
from . import (
    Preflight,
    SetupError,
    Step,
    base_env,
    build_cli_step,
    buildx,
    clone_substrate_step,
    scrubbed,
    tool,
    verify,
    verify_step,
    worker_image,
)

GKE_TOOLS_REPO = "https://github.com/ai-on-gke/substrate-gke.git"
# The substrate-gke commit this flow was written against.
GKE_TOOLS_COMMIT = "0de82014290a31321a9c9f1f6cde48b1d7f48b66"
# The one image repository that every cluster in a project and region shared, before each cluster
# got its own. A cluster set up back then still uses it. Teardown never deletes it, because
# another cluster's images may be in it.
SHARED_REPOSITORY = "substrate-tutorial"
DEFAULT_LOCATION = "us-west1-c"
DEFAULT_CLUSTER = "substrate-tutorial"

_PROJECT = re.compile(r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$")
_LOCATION = re.compile(r"^[a-z]+-[a-z]+[0-9]+(-[a-z])?$")
# A new cluster goes into one zone. A region would put its machines into three zones.
_ZONE = re.compile(r"^[a-z]+-[a-z]+[0-9]+-[a-z]$")
_CLUSTER = re.compile(r"^[a-z]([-a-z0-9]{0,38}[a-z0-9])?$")
_CONTEXT = re.compile(r"^[A-Za-z0-9_.:@/-]{1,200}$")
_REGISTRY = re.compile(r"^[a-z0-9.-]+(:[0-9]+)?(/[a-z0-9._-]+)*$")
_PLATFORM = re.compile(r"^linux/(amd64|arm64)$")


def preflight() -> list[Preflight]:
    checks = [
        tool("git", ["--version"], "Install git."),
        tool("go", ["version"], "Install Go from https://go.dev/doc/install."),
        tool("kubectl", ["version", "--client"], "Install kubectl from https://kubernetes.io/docs/tasks/tools/."),
        tool("docker", ["info", "--format", "{{.ServerVersion}}"], "Install and start Docker. It builds your agent's image."),
        tool("gcloud", ["--version"], "Install the Google Cloud CLI from https://cloud.google.com/sdk/docs/install."),
        tool("gke-gcloud-auth-plugin", ["--version"], "Run: gcloud components install gke-gcloud-auth-plugin"),
    ]
    credentials = tool(
        "gcloud", ["auth", "application-default", "print-access-token"], "Run: gcloud auth application-default login"
    )
    credentials.name = "Google Cloud credentials"
    credentials.detail = "application-default credentials found" if credentials.ok else credentials.detail
    checks.append(credentials)
    docker = next(check for check in checks if check.name == "docker")
    if docker.ok:
        checks.insert(checks.index(docker) + 1, buildx())
    return checks


def tools_dir() -> Path:
    """Where the substrate-gke tools are kept. Read when needed, so it follows the state directory."""
    return config.STATE_DIR / "substrate-gke"


def region_of(location: str) -> str:
    """us-west1-c -> us-west1. A region is returned as it is."""
    parts = location.split("-")
    return "-".join(parts[:2]) if len(parts) == 3 else location


def bucket_name(project: str, cluster: str, location: str) -> str:
    """The snapshot bucket for one cluster. setup-gcp also creates NAME-assets, so NAME is at most 56 characters."""
    name = f"ate-snapshots-{project}-{cluster}-{location}".lower()
    if len(name) <= 56:
        return name
    return name[:47] + "-" + hashlib.sha256(name.encode()).hexdigest()[:8]


def repository_name(cluster: str, location: str) -> str:
    """The image repository of one cluster, and of no other.

    Deleting a cluster deletes its repository. That is only safe when no other
    cluster pushes to it, so the name holds the cluster's name and location.
    Artifact Registry allows 63 characters.
    """
    name = f"{cluster}-{location}".lower()
    if len(name) <= 63:
        return name
    return name[:54] + "-" + hashlib.sha256(name.encode()).hexdigest()[:8]


def registry_of(project: str, location: str, cluster: str) -> str:
    return f"{region_of(location)}-docker.pkg.dev/{project}/{repository_name(cluster, location)}"


def _shared_registry(project: str, location: str) -> str:
    """The registry a cluster was given before each cluster had a repository of its own."""
    return f"{region_of(location)}-docker.pkg.dev/{project}/{SHARED_REPOSITORY}"


def _fetch_gke_tools() -> str:
    """Fetches the pinned substrate-gke commit, which holds setup-gcp and the cleanup script."""
    directory = tools_dir()
    if (directory / "tools" / "setup-gcp" / "go.mod").is_file():
        return "already downloaded"
    directory.mkdir(parents=True, exist_ok=True)
    for argv in (
        ["git", "init", "-q"],
        ["git", "fetch", "-q", "--depth", "1", GKE_TOOLS_REPO, GKE_TOOLS_COMMIT],
        ["git", "checkout", "-q", "FETCH_HEAD"],
    ):
        try:
            result = subprocess.run(argv, cwd=directory, capture_output=True, text=True, timeout=300)
        except (OSError, subprocess.TimeoutExpired) as err:
            raise SetupError(f"{' '.join(argv)} failed: {err}") from None
        if result.returncode != 0:
            raise SetupError(f"{' '.join(argv)} failed:\n{(result.stderr or result.stdout).strip()}")
    return f"Fetched substrate-gke at {GKE_TOOLS_COMMIT[:12]}."


def _environment(project: str, location: str, cluster: str) -> dict[str, str]:
    """Settings shared by setup-gcp and ate-setup."""
    bucket = bucket_name(project, cluster, location)
    return scrubbed(
        {
            **base_env(),
            "PROJECT_ID": project,
            "GCE_REGION": region_of(location),
            "CLUSTER_LOCATION": location,
            "CLUSTER_NAME": cluster,
            "CLUSTER_VERSION": "1.37",
            "RELEASE_CHANNEL": "rapid",
            "NETWORK": "default",
            "SUBNETWORK": "default",
            "ENABLE_DATAPLANE_V2": "true",
            "NODE_MACHINE_TYPE": "c3-standard-4",
            # One node pool is enough for a course, and costs less.
            "SEPARATE_SYSTEM_NODES": "false",
            "ATE_INSTALL_CORDON_SYSTEM_INFRA_COMPONENTS": "false",
            "BUCKET_NAME": bucket,
            "SNAPSHOT_LOCATION": f"gs://{bucket}/",
            "SNAPSHOT_TRANSFER_GSA_NAME": "ate-snapshot-transfer",
            # A registry for the learner's own images, readable by the cluster, and this cluster's alone.
            "CREATE_ARTIFACT_REPOSITORY": "true",
            "ARTIFACT_REGISTRY_REPOSITORY": repository_name(cluster, location),
            "VERSION": config.SUBSTRATE_VERSION,
            "ATE_IMAGE_REPO": config.SUBSTRATE_IMAGE_REPO,
            "ATE_IMAGE_TAG": config.SUBSTRATE_VERSION,
            "ATE_CREDENTIAL_PROVIDER": '{"name":"k8s.io"}',
            "ATE_INGRESS_ALLOWED_SPIFFE_IDS": config.INGRESS_CLIENT_SPIFFE_ID,
            "ATE_ATENET_DATAPLANE": "envoy",
            "ATE_INSTALL_SANDBOX_CLASSES": "gvisor",
        }
    )


def validate(project: str, location: str, cluster: str) -> tuple[str, str, str]:
    location = location or DEFAULT_LOCATION
    cluster = cluster or DEFAULT_CLUSTER
    if not _PROJECT.match(project):
        raise ValueError("Enter the ID of your Google Cloud project, such as my-project-123.")
    if not _LOCATION.match(location):
        raise ValueError("Enter a zone such as us-west1-c, or a region such as us-west1.")
    if not _CLUSTER.match(cluster):
        raise ValueError("A cluster name has lowercase letters, digits, and dashes, and at most 40 characters.")
    return project, location, cluster


def steps(project: str, location: str, cluster: str) -> list[Step]:
    """Creates a GKE cluster and installs Substrate on it. This creates billable resources."""
    project, location, cluster = validate(project.strip(), location.strip(), cluster.strip())
    if not _ZONE.match(location):
        raise ValueError(
            "Choose a zone, such as us-west1-c. In a region, such as us-west1, the cluster gets its machines "
            "three times over, one set per zone, and costs three times as much."
        )
    env = _environment(project, location, cluster)
    registry = registry_of(project, location, cluster)

    def check() -> str:
        # Before anything is recorded or created. The installer does not refuse a cluster that
        # exists: it installs onto it. The tutorial would then treat that cluster as its own,
        # and Delete would remove it.
        settings = Settings.load()
        ours = (settings.gke_project, settings.gke_location, settings.gke_cluster) == (project, location, cluster)
        found = _clusters_named(project, cluster)
        if found and not (ours and found == [location]):
            raise SetupError(
                f"A cluster named {cluster} already exists in project {project}, in {', '.join(found)}, and the "
                "tutorial did not create it. Setting up here would install Substrate onto that cluster, and "
                "deleting the tutorial's cluster later would delete it. Choose another name."
            )
        billing = _billing_enabled(project)
        if billing is False:
            raise SetupError(
                f"Billing is not enabled for project {project}, so Google Cloud will not create a cluster in it. "
                "Enable billing for the project in the Google Cloud console, then set up again."
            )
        resumed = " An earlier setup of this cluster is continued." if found else ""
        unknown = "" if billing else " Whether billing is enabled could not be read, so that was not checked."
        return f"No other cluster is named {cluster} in project {project}.{resumed}{unknown}"

    def remember() -> str:
        # Saved before anything is created, so the page can offer to delete a setup that stops partway.
        settings = Settings.load()
        settings.cluster = ""
        # The registry of the cluster from before is not this one's. Teardown reads it to tell
        # whether this cluster has a repository of its own.
        settings.registry = ""
        settings.gke_project, settings.gke_location, settings.gke_cluster = project, location, cluster
        settings.save()
        return f"Cluster {cluster} in {location}, project {project}."

    def save() -> str:
        # Looking up the image can take a minute. The settings are read after it, so a change
        # the learner saved in that minute is kept.
        image = worker_image()
        settings = Settings.load()
        settings.cluster = "gke"
        settings.registry = registry
        settings.platform = "linux/amd64"
        settings.worker_image = image
        settings.save()
        return f"Images go to {registry}, built for linux/amd64."

    return [
        Step("Check the project and the cluster's name", action=check),
        Step("Remember what is about to be created", action=remember),
        clone_substrate_step(),
        Step("Download the GKE setup tools", action=_fetch_gke_tools),
        Step(
            "Create the GKE cluster, storage, and permissions (about six minutes)",
            ["go", "-C", str(tools_dir() / "tools" / "setup-gcp"), "run", ".", "bootstrap"],
            env=env,
        ),
        Step(
            "Fetch credentials for the new cluster",
            ["gcloud", "container", "clusters", "get-credentials", cluster, "--location", location, "--project", project],
        ),
        Step(
            "Install Substrate",
            [
                "go", "run", "./cmd/ate-setup", "deploy", "ate-system",
                f"--image-repo={config.SUBSTRATE_IMAGE_REPO}",
                f"--image-tag={config.SUBSTRATE_VERSION}",
            ],
            cwd=config.SUBSTRATE_DIR,
            env=env,
        ),
        Step(
            "Let Docker push to your image registry",
            ["gcloud", "auth", "configure-docker", registry.split("/")[0], "--quiet"],
        ),
        build_cli_step(),
        verify_step(),
        Step("Remember the cluster's settings", action=save),
    ]


_DISK_HANDLE = re.compile(r"^projects/([^/]+)/(zones|regions)/([^/]+)/disks/([^/]+)$")


def _disks_file():
    """Disks to delete after the cluster is gone. A file, so a teardown that is run again still knows them."""
    return config.STATE_DIR / "gke-disks.json"


def _recorded_disks() -> list[str]:
    try:
        disks = json.loads(_disks_file().read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return []
    return [d for d in disks if isinstance(d, str)] if isinstance(disks, list) else []


def _record_disks(project: str, cluster: str, location: str = DEFAULT_LOCATION) -> str:
    """Notes the disks behind the cluster's volumes, while the cluster can still be asked.

    Deleting a GKE cluster does not delete the disks its volumes created.
    Substrate's Postgres has a 500 GB one, which would be billed until
    someone found it.
    """
    try:
        described = subprocess.run(
            ["kubectl", "config", "view", "--minify", "-o", "jsonpath={.clusters[0].name}"],
            capture_output=True, text=True, timeout=30, env=command_env(),
        )
        # Only ask the cluster that is about to be deleted. Its disks are the only ones to remove.
        # gcloud names a cluster in a kubeconfig by project, location, and name. All three must
        # match: a cluster of the same name may be alive in another location or project.
        if described.returncode != 0 or described.stdout.strip() != f"gke_{project}_{location}_{cluster}":
            return "The tutorial's kubeconfig does not point at this cluster, so no disks were noted."
        result = subprocess.run(
            ["kubectl", "get", "persistentvolumes", "-o", "json", "--request-timeout=30s"],
            capture_output=True, text=True, timeout=60, env=command_env(),
        )
    except (OSError, subprocess.TimeoutExpired) as err:
        return f"Could not ask the cluster for its volumes ({err}). No disks were noted."
    if result.returncode != 0:
        return "The cluster did not answer, so no disks were noted:\n" + (result.stderr or result.stdout).strip()[-400:]
    try:
        volumes = (json.loads(result.stdout) or {}).get("items") or []
    except (json.JSONDecodeError, AttributeError):
        return "The cluster's answer about its volumes could not be read, so no disks were noted."
    found = []
    for volume in volumes:
        csi = (volume.get("spec") or {}).get("csi") or {}
        handle = csi.get("volumeHandle", "")
        match = _DISK_HANDLE.match(handle)
        if csi.get("driver") == "pd.csi.storage.gke.io" and match and match.group(1) == project:
            found.append(handle)
    disks = sorted(set(_recorded_disks()) | set(found))
    if disks:
        config.STATE_DIR.mkdir(parents=True, exist_ok=True)
        # In one step: this list is the only record of disks that cost money until they are deleted.
        config.write_atomic(_disks_file(), json.dumps(disks, indent=2) + "\n")
    return f"Noted {len(found)} disk(s) to delete once the cluster is gone." if found else "The cluster's volumes use no disks."


def _delete_disks(project: str) -> str:
    """Deletes the disks noted by _record_disks. A disk that is in use again is left alone."""
    lines, failed, others = [], [], []
    for handle in _recorded_disks():
        match = _DISK_HANDLE.match(handle)
        if not match:
            continue
        if match.group(1) != project:
            # Noted for a cluster in another project. Its own teardown deletes it.
            others.append(handle)
            continue
        scope, place, name = match.group(2), match.group(3), match.group(4)
        where = ["--zone" if scope == "zones" else "--region", place, "--project", project]
        described = _gcloud(["compute", "disks", "describe", name, *where, "--format=json(users)"], timeout=120)
        if described.returncode != 0:
            if "was not found" in described.stderr:
                lines.append(f"{name}: already deleted")
            else:
                failed.append(handle)
                lines.append(f"{name}: could not be read:\n{described.stderr.strip()[-300:]}")
            continue
        try:
            users = (json.loads(described.stdout or "{}") or {}).get("users")
        except (json.JSONDecodeError, AttributeError):
            failed.append(handle)
            lines.append(f"{name}: could not be read:\n{described.stdout.strip()[-300:]}")
            continue
        if users:
            lines.append(f"{name}: attached to a machine, left alone")
            continue
        deleted = _gcloud(["compute", "disks", "delete", name, *where, "--quiet"], timeout=600)
        if deleted.returncode != 0:
            failed.append(handle)
            lines.append(f"{name}: could not be deleted:\n{deleted.stderr.strip()[-300:]}")
        else:
            lines.append(f"{name}: deleted")
    remaining = failed + others
    if remaining:
        config.write_atomic(_disks_file(), json.dumps(remaining, indent=2) + "\n")
    else:
        _disks_file().unlink(missing_ok=True)
    if failed:
        raise SetupError("\n".join(lines) + "\nDelete the remaining disks in the Google Cloud console, or try again.")
    return "\n".join(lines) or "No disks to delete."


def _clusters_named(project: str, cluster: str) -> list[str]:
    """The locations in which the project has a cluster of this name. Empty when it has none."""
    listed = _gcloud(
        ["container", "clusters", "list", "--project", project, f"--filter=name={cluster}", "--format=value(name,location)"],
        timeout=120,
    )
    if listed.returncode != 0:
        error = (listed.stderr or listed.stdout).strip()
        if "SERVICE_DISABLED" in error or "has not been used in project" in error or "is disabled" in error:
            # A project that never used GKE has no clusters. Setup switches the service on.
            return []
        raise SetupError(
            f"Could not ask Google Cloud whether project {project} already has a cluster named {cluster}:\n{error[-600:]}"
        )
    found = []
    for line in listed.stdout.splitlines():
        name, _, location = line.partition("\t")
        # The filter also matches a name that differs only in upper and lower case.
        if name.strip() == cluster and location.strip():
            found.append(location.strip())
    return sorted(found)


def _billing_enabled(project: str) -> bool | None:
    """Whether the project can be billed. None when that could not be read."""
    described = _gcloud(["billing", "projects", "describe", project, "--format=value(billingEnabled)"], timeout=60)
    answer = described.stdout.strip().lower()
    if described.returncode != 0 or answer not in ("true", "false"):
        return None
    return answer == "true"


def _gcloud(args: list[str], timeout: float) -> subprocess.CompletedProcess:
    """Runs gcloud. A gcloud that is missing or hangs is reported as a failed command, not raised."""
    argv = ["gcloud", *args]
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as err:
        return subprocess.CompletedProcess(argv, 1, "", str(err))


def teardown_steps(project: str, location: str, cluster: str) -> list[Step]:
    """Deletes what steps() created for one cluster, and keeps what a project's clusters share.

    The image repository that is deleted is the cluster's own, named after it.
    A cluster from before each had its own pushed to one repository per region.
    That one is never named here, so it is never deleted.
    """
    project, location, cluster = validate(project, location, cluster)
    found = [
        Step("Download the GKE setup tools", action=_fetch_gke_tools),
        Step("Note the disks behind the cluster's volumes", action=lambda: _record_disks(project, cluster, location)),
        Step(
            "Delete the cluster, its buckets, and the image repository",
            [
                str(tools_dir() / "tools" / "cleanup-gcp"),
                "--project", project, "--cluster", cluster, "--location", location,
                "--bucket", bucket_name(project, cluster, location),
                "--repository", repository_name(cluster, location), "--delete-repository", "--cluster-scoped", "--yes",
            ],
            env=scrubbed({"NO_DEV_ENV": "1"}),
        ),
        Step("Delete the disks the cluster left behind", action=lambda: _delete_disks(project)),
    ]
    if Settings.load().registry == _shared_registry(project, location):
        region = region_of(location)
        kept = (
            f"This cluster pushed its images to the repository {SHARED_REPOSITORY} in {region}, which other "
            "clusters in the project may share. It is kept, with the images in it. When no cluster uses it, "
            f"delete it with: gcloud artifacts repositories delete {SHARED_REPOSITORY} --location={region} --project={project}"
        )
        found.append(Step("Keep the image repository that clusters shared", action=lambda: kept))
    return found


def existing_steps(context: str, registry: str, platform: str) -> list[Step]:
    """Uses a cluster that already runs Substrate, through one of the learner's kubectl contexts."""
    context, registry, platform = context.strip(), registry.strip().rstrip("/"), (platform.strip() or "linux/amd64")
    if not _CONTEXT.match(context):
        raise ValueError("Enter the name of a kubectl context, as shown by kubectl config get-contexts.")
    if not _REGISTRY.match(registry):
        raise ValueError("Enter the registry your cluster can pull from, such as us-docker.pkg.dev/my-project/my-repo.")
    if not _PLATFORM.match(platform):
        raise ValueError("The platform is linux/amd64 or linux/arm64.")

    # The context, read in the first step and written to the tutorial's kubeconfig only in the last.
    #
    # Until then the tutorial's kubeconfig and its settings still describe the cluster from
    # before. The two must change together: the tutorial may restart pods on a cluster it
    # created, and never on one the learner brought. A setup that fails halfway must not leave
    # the kubeconfig pointing at the brought cluster while the settings still say "created here".
    copied = {"kubeconfig": ""}

    def read_context() -> str:
        # Read from the learner's own kubeconfig.
        try:
            result = subprocess.run(
                ["kubectl", "config", "view", "--minify", "--flatten", f"--context={context}"],
                capture_output=True, text=True, timeout=30, env=os.environ.copy(),
            )
        except (OSError, subprocess.TimeoutExpired) as err:
            raise SetupError(f"Could not read the context {context}: {err}") from None
        if result.returncode != 0 or not result.stdout.strip():
            raise SetupError(f"Could not read the context {context}:\n{(result.stderr or result.stdout).strip()}")
        copied["kubeconfig"] = result.stdout
        return f"Read the context {context}. Your own kubeconfig is unchanged."

    def check() -> str:
        # Asked through a file that exists only for this question.
        config.STATE_DIR.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(prefix="kubeconfig-", dir=config.STATE_DIR)
        candidate = Path(name)
        try:
            with os.fdopen(handle, "w") as file:
                file.write(copied["kubeconfig"])
            return verify(candidate)
        finally:
            candidate.unlink(missing_ok=True)

    def save() -> str:
        # Looking up the image can take a minute. The settings are read after it, so a change
        # the learner saved in that minute is kept.
        image = worker_image()
        settings = Settings.load()
        settings.cluster = "existing"
        settings.registry = registry
        settings.platform = platform
        settings.worker_image = image
        # The settings first. If writing the kubeconfig fails, the tutorial treats the cluster
        # from before as one it must not change, which is the safe mistake.
        settings.save()
        _write_private(config.KUBECONFIG, copied["kubeconfig"])
        return f"Copied the context {context}. Images go to {registry}, built for {platform}."

    return [
        Step("Read the kubectl context", action=read_context),
        clone_substrate_step(),
        build_cli_step(),
        Step("Check that Substrate answers", action=check),
        Step("Remember the cluster's settings", action=save),
    ]


def _write_private(path: Path, text: str) -> None:
    """Writes a file only the learner can read, in one move, so nothing reads half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(prefix=path.name + "-", dir=path.parent)
    try:
        with os.fdopen(handle, "w") as file:
            file.write(text)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
