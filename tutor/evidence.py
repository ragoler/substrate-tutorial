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


"""Collects the cluster views the tutor gets to see for a step."""

from __future__ import annotations

from . import cluster, config
from .lessons import Step

_ACTORS = ("alice", "bob", "carol")


def _table(result) -> str:
    return cluster.error_text(result) if result.returncode != 0 else "\n".join(
        line for line in result.stdout.splitlines() if not line.startswith("Warning: no --token-file")
    )


def collect(step: Step) -> dict[str, str]:
    """Returns short, human-readable views of the cluster. Empty for steps that need none."""
    if not step.needs_cluster:
        return {}
    views: dict[str, str] = {}
    workers = cluster.ate("get", "workers")
    if workers.returncode != 0:
        # Nothing else will answer either.
        return {"kubectl ate get workers": _table(workers)}
    views["kubectl ate get workers"] = _table(workers)
    views[f"kubectl get pods -n {config.WORKER_NAMESPACE}"] = _table(cluster.kubectl("get", "pods", "-n", config.WORKER_NAMESPACE))
    views[f"kubectl ate get actor-templates -a {config.ATESPACE}"] = _table(cluster.ate("get", "actor-templates", "-a", config.ATESPACE))
    for name in (config.TEMPLATE_V1, config.TEMPLATE_V2):
        template = cluster.get_template(name)
        error = (((template or {}).get("status") or {}).get("goldenSnapshotStatus") or {}).get("errorMessage")
        if error:
            views[f"golden snapshot error of template {name}"] = error
    views[f"kubectl ate get actors -a {config.ATESPACE}"] = _table(cluster.ate("get", "actors", "-a", config.ATESPACE))
    for actor in cluster.list_actors():
        name = (actor.get("metadata") or {}).get("name", "")
        if name in _ACTORS and cluster.actor_state(actor) == "ACTOR_STATE_RUNNING":
            logs = cluster.actor_logs(name, lines=25)
            if logs:
                views[f"last log lines of actor {name}"] = logs
    policy = cluster.ate("get", "egress-policy", "carol", "-a", config.ATESPACE, "-o", "yaml")
    if policy.returncode == 0:
        views["egress policy of actor carol"] = _table(policy)
    return views
