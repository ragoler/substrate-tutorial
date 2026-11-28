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

from .. import config
from ..config import Settings
from ..environment import command_env
from . import Preflight, SetupError, Step, base_env, build_cli_step, clone_substrate_step, scrubbed, tool, verify_step, worker_image

GKE_TOOLS_REPO = "https://github.com/ai-on-gke/substrate-gke.git"
# The substrate-gke commit this flow was written against.
GKE_TOOLS_COMMIT = "0de82014290a31321a9c9f1f6cde48b1d7f48b66"
GKE_TOOLS_DIR = config.STATE_DIR / "substrate-gke"
REPOSITORY = "substrate-tutorial"
DEFAULT_LOCATION = "us-west1-c"
DEFAULT_CLUSTER = "substrate-tutorial"

_PROJECT = re.compile(r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$")
_LOCATION = re.compile(r"^[a-z]+-[a-z]+[0-9](-[a-z])?$")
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
    return checks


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


def registry_of(project: str, location: str) -> str:
    return f"{region_of(location)}-docker.pkg.dev/{project}/{REPOSITORY}"


def _fetch_gke_tools() -> str:
    """Fetches the pinned substrate-gke commit, which holds setup-gcp and the cleanup script."""
    if (GKE_TOOLS_DIR / "tools" / "setup-gcp" / "go.mod").is_file():
        return "already downloaded"
    GKE_TOOLS_DIR.mkdir(parents=True, exist_ok=True)
    for argv in (
        ["git", "init", "-q"],
        ["git", "fetch", "-q", "--depth", "1", GKE_TOOLS_REPO, GKE_TOOLS_COMMIT],
        ["git", "checkout", "-q", "FETCH_HEAD"],
    ):
        result = subprocess.run(argv, cwd=GKE_TOOLS_DIR, capture_output=True, text=True, timeout=300)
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
            # A registry for the learner's own images, readable by the cluster.
            "CREATE_ARTIFACT_REPOSITORY": "true",
            "ARTIFACT_REGISTRY_REPOSITORY": REPOSITORY,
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
    env = _environment(project, location, cluster)
    registry = registry_of(project, location)

    def remember() -> str:
        # Saved before anything is created, so the page can offer to delete a setup that stops partway.
        settings = Settings.load()
        settings.cluster = ""
        settings.gke_project, settings.gke_location, settings.gke_cluster = project, location, cluster
        settings.save()
        return f"Cluster {cluster} in {location}, project {project}."

    def save() -> str:
        settings = Settings.load()
        settings.cluster = "gke"
        settings.registry = registry
        settings.platform = "linux/amd64"
        settings.worker_image = worker_image()
        settings.save()
        return f"Images go to {registry}, built for linux/amd64."

    return [
        Step("Remember what is about to be created", action=remember),
        clone_substrate_step(),
        Step("Download the GKE setup tools", action=_fetch_gke_tools),
        Step(
            "Create the GKE cluster, storage, and permissions (about six minutes)",
            ["go", "-C", str(GKE_TOOLS_DIR / "tools" / "setup-gcp"), "run", ".", "bootstrap"],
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


def _record_disks(project: str, cluster: str) -> str:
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
        if described.returncode != 0 or not described.stdout.strip().endswith(f"_{cluster}"):
            return "The tutorial's kubeconfig does not point at this cluster, so no disks were noted."
        result = subprocess.run(
            ["kubectl", "get", "persistentvolumes", "-o", "json", "--request-timeout=30s"],
            capture_output=True, text=True, timeout=60, env=command_env(),
        )
    except (OSError, subprocess.TimeoutExpired) as err:
        return f"Could not ask the cluster for its volumes ({err}). No disks were noted."
    if result.returncode != 0:
        return "The cluster did not answer, so no disks were noted:\n" + (result.stderr or result.stdout).strip()[-400:]
    found = []
    for volume in json.loads(result.stdout).get("items", []):
        csi = (volume.get("spec") or {}).get("csi") or {}
        handle = csi.get("volumeHandle", "")
        match = _DISK_HANDLE.match(handle)
        if csi.get("driver") == "pd.csi.storage.gke.io" and match and match.group(1) == project:
            found.append(handle)
    disks = sorted(set(_recorded_disks()) | set(found))
    if disks:
        config.STATE_DIR.mkdir(parents=True, exist_ok=True)
        _disks_file().write_text(json.dumps(disks, indent=2) + "\n")
    return f"Noted {len(found)} disk(s) to delete once the cluster is gone." if found else "The cluster's volumes use no disks."


def _delete_disks(project: str) -> str:
    """Deletes the disks noted by _record_disks. A disk that is in use again is left alone."""
    lines, kept = [], []
    for handle in _recorded_disks():
        match = _DISK_HANDLE.match(handle)
        if not match or match.group(1) != project:
            continue
        scope, place, name = match.group(2), match.group(3), match.group(4)
        where = ["--zone" if scope == "zones" else "--region", place, "--project", project]
        described = subprocess.run(
            ["gcloud", "compute", "disks", "describe", name, *where, "--format=json(users)"],
            capture_output=True, text=True, timeout=120,
        )
        if described.returncode != 0:
            if "was not found" in described.stderr:
                lines.append(f"{name}: already deleted")
            else:
                kept.append(handle)
                lines.append(f"{name}: could not be read:\n{described.stderr.strip()[-300:]}")
            continue
        if (json.loads(described.stdout or "{}") or {}).get("users"):
            lines.append(f"{name}: attached to a machine, left alone")
            continue
        deleted = subprocess.run(
            ["gcloud", "compute", "disks", "delete", name, *where, "--quiet"],
            capture_output=True, text=True, timeout=600,
        )
        if deleted.returncode != 0:
            kept.append(handle)
            lines.append(f"{name}: could not be deleted:\n{deleted.stderr.strip()[-300:]}")
        else:
            lines.append(f"{name}: deleted")
    if kept:
        _disks_file().write_text(json.dumps(kept, indent=2) + "\n")
        raise SetupError("\n".join(lines) + "\nDelete the remaining disks in the Google Cloud console, or try again.")
    _disks_file().unlink(missing_ok=True)
    return "\n".join(lines) or "No disks to delete."


def teardown_steps(project: str, location: str, cluster: str) -> list[Step]:
    """Deletes what steps() created for one cluster, and keeps what a project's clusters share."""
    project, location, cluster = validate(project, location, cluster)
    return [
        Step("Download the GKE setup tools", action=_fetch_gke_tools),
        Step("Note the disks behind the cluster's volumes", action=lambda: _record_disks(project, cluster)),
        Step(
            "Delete the cluster, its buckets, and the image repository",
            [
                str(GKE_TOOLS_DIR / "tools" / "cleanup-gcp"),
                "--project", project, "--cluster", cluster, "--location", location,
                "--bucket", bucket_name(project, cluster, location),
                "--repository", REPOSITORY, "--delete-repository", "--cluster-scoped", "--yes",
            ],
            env=scrubbed({"NO_DEV_ENV": "1"}),
        ),
        Step("Delete the disks the cluster left behind", action=lambda: _delete_disks(project)),
    ]


def existing_steps(context: str, registry: str, platform: str) -> list[Step]:
    """Uses a cluster that already runs Substrate, through one of the learner's kubectl contexts."""
    context, registry, platform = context.strip(), registry.strip().rstrip("/"), (platform.strip() or "linux/amd64")
    if not _CONTEXT.match(context):
        raise ValueError("Enter the name of a kubectl context, as shown by kubectl config get-contexts.")
    if not _REGISTRY.match(registry):
        raise ValueError("Enter the registry your cluster can pull from, such as us-docker.pkg.dev/my-project/my-repo.")
    if not _PLATFORM.match(platform):
        raise ValueError("The platform is linux/amd64 or linux/arm64.")

    def copy_context() -> str:
        # Read from the learner's own kubeconfig, write a copy of one context to the tutorial's.
        env = os.environ.copy()
        result = subprocess.run(
            ["kubectl", "config", "view", "--minify", "--flatten", f"--context={context}"],
            capture_output=True, text=True, timeout=30, env=env,
        )
        if result.returncode != 0 or not result.stdout.strip():
            raise SetupError(f"Could not read the context {context}:\n{(result.stderr or result.stdout).strip()}")
        config.STATE_DIR.mkdir(parents=True, exist_ok=True)
        config.KUBECONFIG.touch(mode=0o600, exist_ok=True)
        config.KUBECONFIG.chmod(0o600)
        config.KUBECONFIG.write_text(result.stdout)
        return f"Copied the context {context}. Your own kubeconfig is unchanged."

    def save() -> str:
        settings = Settings.load()
        settings.cluster = "existing"
        settings.registry = registry
        settings.platform = platform
        settings.worker_image = worker_image()
        settings.save()
        return f"Images go to {registry}, built for {platform}."

    return [
        Step("Copy the kubectl context", action=copy_context),
        clone_substrate_step(),
        build_cli_step(),
        verify_step(),
        Step("Remember the cluster's settings", action=save),
    ]
