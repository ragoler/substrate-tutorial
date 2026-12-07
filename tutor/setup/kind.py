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


"""A local cluster with kind, running inside Docker on the learner's machine."""

from __future__ import annotations

import subprocess

from .. import config
from ..config import Settings
from ..environment import command_env
from . import Preflight, Step, base_env, build_cli_step, buildx, clone_substrate_step, scrubbed, tool, verify_step, worker_image

_DOCKER_FIX = "Install Docker Desktop, or another Docker engine, and start it."
_MIN_MEMORY_BYTES = 3_500_000_000
# The containers hack/create-kind-cluster.sh starts: the cluster's one node, and the image registry.
_NODE_CONTAINER = f"{config.KIND_CLUSTER_NAME}-control-plane"
_REGISTRY_CONTAINER = "kind-registry"


def preflight() -> list[Preflight]:
    checks = [
        tool("git", ["--version"], "Install git."),
        tool("go", ["version"], "Install Go from https://go.dev/doc/install. Substrate's installer is run from source."),
        tool("kubectl", ["version", "--client"], "Install kubectl from https://kubernetes.io/docs/tasks/tools/."),
    ]
    docker = tool("docker", ["info", "--format", "{{.ServerVersion}}"], _DOCKER_FIX)
    running = docker.ok
    if docker.ok:
        docker.detail = f"engine {docker.detail}"
        try:
            memory = subprocess.run(["docker", "info", "--format", "{{.MemTotal}}"], capture_output=True, text=True, timeout=20)
            total = int(memory.stdout.strip())
        except (OSError, subprocess.TimeoutExpired, ValueError):
            # Docker answered a moment ago. Not knowing its memory is no reason to refuse.
            total = 0
        if total and total < _MIN_MEMORY_BYTES:
            docker = Preflight(
                "docker", False, f"Docker has {total / 1e9:.1f} GB of memory", "Give Docker at least 4 GB of memory in its settings."
            )
    checks.append(docker)
    if running:
        checks.append(buildx())
    return checks


def left_behind() -> list[str]:
    """The containers of a local cluster that exist on this machine, whether or not setup finished.

    A setup that stops partway saves no settings, so nothing else records that
    it created these. teardown_steps() removes them.
    """
    try:
        result = subprocess.run(
            ["docker", "ps", "--all", "--format", "{{.Names}}"], capture_output=True, text=True, timeout=20
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if result.returncode != 0:
        return []
    return [name for name in result.stdout.split() if name in (_NODE_CONTAINER, _REGISTRY_CONTAINER)]


def _cluster_exists() -> str | None:
    """Recognizes the tutorial's own kind cluster, and no other cluster the kubeconfig may name."""
    if not config.KUBECONFIG.is_file():
        return None
    try:
        result = subprocess.run(
            ["kubectl", f"--context=kind-{config.KIND_CLUSTER_NAME}", "get", "nodes", "-o", "name"],
            capture_output=True, text=True, timeout=30, env=command_env(),
        )
    except subprocess.TimeoutExpired:
        return None
    return "the cluster already exists" if result.returncode == 0 and result.stdout.strip() else None


def steps() -> list[Step]:
    env = scrubbed({**base_env(), "KIND_CLUSTER_NAME": config.KIND_CLUSTER_NAME, "ATE_INSTALL_KIND": "true"})

    def save() -> str:
        # Looking up the image can take a minute. The settings are read after it, so a change
        # the learner saved in that minute is kept.
        image = worker_image()
        settings = Settings.load()
        settings.cluster = "kind"
        settings.registry = config.KIND_REGISTRY
        settings.platform = config.host_platform()
        settings.worker_image = image
        settings.save()
        return f"Images go to {settings.registry}, built for {settings.platform}."

    return [
        clone_substrate_step(),
        Step(
            "Create a local cluster and image registry",
            ["hack/create-kind-cluster.sh"],
            cwd=config.SUBSTRATE_DIR,
            env=env,
            skip=_cluster_exists,
        ),
        # Before anything is installed. The tutorial's kubeconfig may also name a cluster from an
        # earlier setup, such as one on GKE, and the installer installs into whichever is current.
        Step("Point kubectl at the local cluster", ["kubectl", "config", "use-context", f"kind-{config.KIND_CLUSTER_NAME}"]),
        Step(
            "Install Substrate",
            [
                "go", "run", "./cmd/ate-setup", "deploy", "ate-system",
                '--credential-provider={"name":"k8s.io"}',
                f"--ingress-allowed-spiffe-ids={config.INGRESS_CLIENT_SPIFFE_ID}",
                f"--image-repo={config.SUBSTRATE_IMAGE_REPO}",
                f"--image-tag={config.SUBSTRATE_VERSION}",
            ],
            cwd=config.SUBSTRATE_DIR,
            env=env,
        ),
        build_cli_step(),
        verify_step(),
        Step("Remember the cluster's settings", action=save),
    ]


def teardown_steps() -> list[Step]:
    env = scrubbed({**base_env(), "KIND_CLUSTER_NAME": config.KIND_CLUSTER_NAME})
    return [
        # The script that deletes the cluster is part of the release. A setup that stopped early may not have it yet.
        clone_substrate_step(),
        Step("Delete the local cluster and its registry", ["hack/delete-kind-cluster.sh"], cwd=config.SUBSTRATE_DIR, env=env),
    ]
