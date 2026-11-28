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

"""Loads chapters: ordered steps written in markdown, plus the files each step uses.

A step with no check in its front matter is a page to read, with no exercise.

A chapter directory holds chapter.yaml, one markdown file per step, and
files/<step-id>/{start,solution}/ with the state of the learner's files at the
start and at the end of each step. A file a step does not list carries over
from the step before.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from markdown_it import MarkdownIt

from . import config

_VARIABLE = re.compile(r"\{\{([A-Z0-9_]+)\}\}")
# {{#if NAME}} ... {{/if}} keeps its content when the variable is not empty.
_CONDITIONAL = re.compile(r"\{\{#if ([A-Z0-9_]+)\}\}\n?(.*?)\{\{/if\}\}\n?", re.S)
_markdown = MarkdownIt("commonmark", {"html": False}).enable("table")
# For text the repository does not control, such as the tutor's answers: no images either.
_untrusted_markdown = MarkdownIt("commonmark", {"html": False}).enable("table").disable("image")


class LessonError(ValueError):
    """A lesson file that cannot be loaded."""


@dataclass
class Step:
    id: str
    index: int
    title: str
    part: str
    summary: str
    files: list[str]
    check: str
    hints: list[str]
    body: str
    needs_cluster: bool = True

    @property
    def is_page(self) -> bool:
        """A page to read, such as the chapter's summary: no exercise and no check."""
        return not self.check


@dataclass
class Chapter:
    id: str
    title: str
    directory: Path
    steps: list[Step] = field(default_factory=list)

    @property
    def exercises(self) -> list[Step]:
        """The steps that have a check. Pages are not counted or numbered."""
        return [step for step in self.steps if not step.is_page]

    def step(self, step_id: str) -> Step:
        for step in self.steps:
            if step.id == step_id:
                return step
        raise KeyError(step_id)


def substitute(text: str, variables: dict[str, str]) -> str:
    """Resolves {{#if NAME}} blocks, then replaces {{NAME}} with its value. Unknown names are an error."""

    def lookup(name: str) -> str:
        if name not in variables:
            raise LessonError(f"unknown variable {{{{{name}}}}}")
        return variables[name]

    text = _CONDITIONAL.sub(lambda match: match.group(2) if lookup(match.group(1)) else "", text)
    return _VARIABLE.sub(lambda match: lookup(match.group(1)), text)


def variable_names(text: str) -> set[str]:
    return set(_VARIABLE.findall(text))


def _split_front_matter(path: Path) -> tuple[dict, str]:
    text = path.read_text()
    if not text.startswith("---\n"):
        raise LessonError(f"{path}: missing front matter")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise LessonError(f"{path}: unterminated front matter")
    meta = yaml.safe_load(text[4:end]) or {}
    return meta, text[end + 5 :]


def load_chapter(chapter_id: str = "beginner") -> Chapter:
    directory = config.LESSONS_DIR / chapter_id
    outline = yaml.safe_load((directory / "chapter.yaml").read_text())
    chapter = Chapter(id=chapter_id, title=outline["title"], directory=directory)
    for index, step_id in enumerate(outline["steps"]):
        meta, body = _split_front_matter(directory / f"{step_id}.md")
        missing = {"title", "part", "summary"} - meta.keys()
        if missing:
            raise LessonError(f"{step_id}: front matter is missing {sorted(missing)}")
        chapter.steps.append(
            Step(
                id=step_id,
                index=index,
                title=meta["title"],
                part=meta["part"],
                summary=meta["summary"],
                files=list(meta.get("files", [])),
                check=meta.get("check", ""),
                hints=list(meta.get("hints", [])),
                body=body,
                needs_cluster=bool(meta.get("needs_cluster", True)),
            )
        )
    return chapter


def render(step: Step, variables: dict[str, str]) -> str:
    """Returns the step's lesson text as HTML."""
    return _markdown.render(substitute(step.body, variables))


def render_markdown(text: str) -> str:
    """Renders untrusted markdown, such as the tutor's reply. Raw HTML is escaped and images are left as text."""
    return _untrusted_markdown.render(text)


def _file(chapter: Chapter, index: int, kind: str, name: str) -> Path:
    return chapter.directory / "files" / chapter.steps[index].id / kind / name


def start_state(chapter: Chapter, index: int, name: str) -> str | None:
    """Content of a file as it should be when the learner begins a step."""
    path = _file(chapter, index, "start", name)
    if path.is_file():
        return path.read_text()
    if index == 0:
        return None
    return solution_state(chapter, index - 1, name)


def solution_state(chapter: Chapter, index: int, name: str) -> str | None:
    """Content of a file once the step is done."""
    path = _file(chapter, index, "solution", name)
    if path.is_file():
        return path.read_text()
    return start_state(chapter, index, name)


def strip_license(text: str) -> str:
    """Drops the license header that repository files carry, for the learner's copy."""
    lines = text.splitlines(keepends=True)
    if not lines or "Copyright" not in lines[0]:
        return text
    index = 0
    while index < len(lines) and lines[index].startswith("#"):
        index += 1
    while index < len(lines) and not lines[index].strip():
        index += 1
    return "".join(lines[index:])


def learner_file(chapter: Chapter, index: int, name: str, kind: str, variables: dict[str, str]) -> str | None:
    """A start or solution file as the learner sees it: no license header, variables filled in."""
    state = start_state if kind == "start" else solution_state
    text = state(chapter, index, name)
    if text is None:
        return None
    return substitute(strip_license(text), variables)
