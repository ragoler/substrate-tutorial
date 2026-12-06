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


"""Collects the cluster views the tutor gets to see for a step.

The views follow the course. A step is shown the actors, templates, tags,
and egress policies of its own chapter and of the chapters that one builds
on, the newest first, and nothing is changed on the cluster.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable

from . import cluster, config, lessons
from .lessons import Step


@dataclass(frozen=True)
class Uses:
    """What one chapter puts on the cluster."""

    templates: tuple[str, ...] = ()
    actors: tuple[str, ...] = ()
    # Every actor whose name starts with this belongs to the chapter, such as the front door's.
    prefix: str = ""
    # Whether the chapter's actors get an egress policy, and whether it works with tags.
    policies: bool = True
    tags: bool = False

    def owns(self, actor: str) -> bool:
        return actor in self.actors or bool(self.prefix and actor.startswith(self.prefix))


# By chapter id. A test checks that every chapter of the course is here.
CHAPTERS: dict[str, Uses] = {
    "your-first-actor": Uses(templates=(config.TEMPLATE_V1,), actors=("alice", "bob"), policies=False),
    "a-real-model": Uses(templates=(config.TEMPLATE_V2,), actors=("carol",)),
    "state-that-lasts": Uses(templates=(config.TEMPLATE_V3, config.TEMPLATE_V4, config.TEMPLATE_V4_LEAN), actors=("dave", "erin")),
    "save-points-and-copies": Uses(templates=(config.TEMPLATE_V5,), actors=("frank", "grace"), tags=True),
    "a-front-door": Uses(templates=(config.TEMPLATE_V5,), prefix=config.USER_PREFIX, tags=True),
}
# How many actors get their log lines and their policy shown. The tutor's prompt has to stay short.
_MOST_ACTORS = 3
_LOG_LINES = 25


def _table(result) -> str:
    return cluster.error_text(result) if result.returncode != 0 else "\n".join(
        line for line in result.stdout.splitlines() if not line.startswith("Warning: no --token-file")
    )


def _lineage(step: Step) -> list[Uses]:
    """What the step's chapter uses, then what the chapters before it use: the newest first."""
    try:
        chapters = lessons.load_course().chapter(step.chapter).lineage
    except (KeyError, lessons.LessonError):
        chapters = []
    found = [CHAPTERS[chapter.id] for chapter in reversed(chapters) if chapter.id in CHAPTERS]
    # A chapter this module has not heard of is shown everything there is.
    return found or list(reversed(CHAPTERS.values()))


def _golden_error(name: str) -> str:
    template = cluster.get_template(name)
    return (((template or {}).get("status") or {}).get("goldenSnapshotStatus") or {}).get("errorMessage") or ""


def _logs(name: str) -> str:
    return "\n".join(cluster.actor_logs(name).splitlines()[-_LOG_LINES:])


def _policy(name: str) -> str:
    result = cluster.ate("get", "egress-policy", name, "-a", config.ATESPACE, "-o", "yaml")
    return _table(result).strip() or "none"


def collect(step: Step) -> dict[str, str]:
    """Returns short, human-readable views of the cluster. Empty for steps that need none."""
    if not step.needs_cluster:
        return {}
    workers = cluster.ate("get", "workers")
    if workers.returncode != 0:
        # Nothing else will answer either.
        return {"kubectl ate get workers": _table(workers)}
    lineage = _lineage(step)
    current = lineage[0]
    templates = list(dict.fromkeys(name for uses in lineage for name in uses.templates))
    # The actors that exist, the current chapter's first.
    actors = sorted(
        (actor for actor in cluster.list_actors() if any(uses.owns(_name(actor)) for uses in lineage)),
        key=lambda actor: next(index for index, uses in enumerate(lineage) if uses.owns(_name(actor))),
    )
    running = [_name(a) for a in actors if cluster.actor_state(a) == "ACTOR_STATE_RUNNING"][:_MOST_ACTORS]
    with_policy = [_name(a) for a in actors if current.policies and current.owns(_name(a))][:_MOST_ACTORS]

    # Every view is one or two commands. They do not depend on each other, so they run side by side.
    views: list[tuple[str, Callable[[], str]]] = [
        (f"kubectl get pods -n {config.WORKER_NAMESPACE}", lambda: _table(cluster.kubectl("get", "pods", "-n", config.WORKER_NAMESPACE))),
        (
            f"kubectl ate get actor-templates -a {config.ATESPACE}",
            lambda: _table(cluster.ate("get", "actor-templates", "-a", config.ATESPACE)),
        ),
    ]
    views += [(f"golden snapshot error of template {name}", lambda name=name: _golden_error(name)) for name in templates]
    views.append((f"kubectl ate get actors -a {config.ATESPACE}", lambda: _table(cluster.ate("get", "actors", "-a", config.ATESPACE))))
    if any(uses.tags for uses in lineage):
        views.append((f"kubectl ate get tags -a {config.ATESPACE}", lambda: _table(cluster.ate("get", "tags", "-a", config.ATESPACE))))
    views += [(f"last log lines of actor {name}", lambda name=name: _logs(name)) for name in running]
    views += [(f"egress policy of actor {name}", lambda name=name: _policy(name)) for name in with_policy]
    with ThreadPoolExecutor(max_workers=8) as pool:
        texts = list(pool.map(lambda view: view[1](), views))
    found = {"kubectl ate get workers": _table(workers)}
    # A template without an error and an actor that printed nothing are left out.
    found.update({title: text for (title, _), text in zip(views, texts) if text})
    return found


def _name(actor: dict) -> str:
    return (actor.get("metadata") or {}).get("name", "")
