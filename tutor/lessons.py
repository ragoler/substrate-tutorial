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

"""Loads the course: tracks of chapters, each an ordered list of steps written in markdown.

lessons/course.yaml lists the tracks and the chapters in each. A step with no
check in its front matter is a page to read, with no exercise.

A chapter directory holds chapter.yaml, one markdown file per step, and
files/<step-id>/{start,solution}/ with the state of the learner's files at the
start and at the end of each step. A file a step does not list carries over
from the step before, and into a chapter from the chapter it starts from.
reference.md is what the tutor is told about the chapter's commands and fields.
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
    # The id of the chapter the step belongs to.
    chapter: str = ""

    @property
    def key(self) -> str:
        """Names the step across the whole course, as "chapter/step"."""
        return f"{self.chapter}/{self.id}"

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
    summary: str = ""
    level: str = ""
    minutes: int = 0
    # The id of the chapter whose end state this one begins with, if any.
    starts_from: str = ""
    needs_model: bool = False
    # The first Substrate minor release the chapter works with, and the release its walk last passed on.
    since: str = ""
    verified: str = ""
    # Raised when the content changes in a way a learner would notice.
    revision: int = 1
    # The Substrate commands and manifest fields the chapter teaches.
    uses: list[str] = field(default_factory=list)
    # What the tutor is told about this chapter's commands and fields.
    reference: str = ""
    # The chapter named by starts_from, once the course is loaded.
    before: "Chapter | None" = field(default=None, repr=False)

    @property
    def lineage(self) -> "list[Chapter]":
        """The chapters this one builds on, oldest first, then this one."""
        return ([*self.before.lineage] if self.before else []) + [self]

    @property
    def exercises(self) -> list[Step]:
        """The steps that have a check. Pages are not counted or numbered."""
        return [step for step in self.steps if not step.is_page]

    def step(self, step_id: str) -> Step:
        for step in self.steps:
            if step.id == step_id:
                return step
        raise KeyError(step_id)


# The chapters that the single chapter of the first version was split into.
_FROM_THE_OLD_CHAPTER = ("your-first-actor", "a-real-model")


@dataclass
class Planned:
    """A chapter that does not exist yet. The course map lists it without a link."""

    title: str
    summary: str = ""


@dataclass
class Track:
    id: str
    title: str
    summary: str = ""
    chapters: list[Chapter] = field(default_factory=list)
    planned: list[Planned] = field(default_factory=list)


@dataclass
class Course:
    title: str
    tracks: list[Track] = field(default_factory=list)

    @property
    def chapters(self) -> list[Chapter]:
        return [chapter for track in self.tracks for chapter in track.chapters]

    def chapter(self, chapter_id: str) -> Chapter:
        for chapter in self.chapters:
            if chapter.id == chapter_id:
                return chapter
        raise KeyError(chapter_id)

    def step(self, key: str) -> tuple[Chapter, Step]:
        """Finds a step by its key, "chapter/step"."""
        chapter_id, _, step_id = key.partition("/")
        chapter = self.chapter(chapter_id)
        return chapter, chapter.step(step_id)

    def key_of_old_id(self, step_id: str) -> str | None:
        """The key of a step that an earlier version of the tutorial knew by its id alone.

        The course was one chapter then, with steps numbered 01 to 15. That
        chapter became the two named in _FROM_THE_OLD_CHAPTER. A step is
        recognised by the rest of its id, which did not change. Chapters added
        since are not searched, so a new step cannot be taken for an old one.
        """
        name = step_id.partition("-")[2]
        # The one closing page of the old chapter is now the later chapter's.
        for chapter_id in reversed(_FROM_THE_OLD_CHAPTER):
            try:
                chapter = self.chapter(chapter_id)
            except KeyError:
                continue
            for step in chapter.steps:
                if name and step.id.partition("-")[2] == name:
                    return step.key
        return None


def substitute(text: str, variables: dict[str, str]) -> str:
    """Resolves {{#if NAME}} blocks, then replaces {{NAME}} with its value. Unknown names are an error."""

    def lookup(name: str) -> str:
        if name not in variables:
            raise LessonError(f"unknown variable {{{{{name}}}}}")
        return variables[name]

    text = _CONDITIONAL.sub(lambda match: match.group(2) if lookup(match.group(1)) else "", text)
    return _VARIABLE.sub(lambda match: lookup(match.group(1)), text)


def variable_names(text: str) -> set[str]:
    """The variables a text needs: the ones it shows, and the ones an {{#if NAME}} block asks about."""
    return set(_VARIABLE.findall(text)) | {match.group(1) for match in _CONDITIONAL.finditer(text)}


def _split_front_matter(path: Path) -> tuple[dict, str]:
    text = path.read_text()
    if not text.startswith("---\n"):
        raise LessonError(f"{path}: missing front matter")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise LessonError(f"{path}: unterminated front matter")
    meta = yaml.safe_load(text[4:end]) or {}
    return meta, text[end + 5 :]


class _NoDuplicateKeys(yaml.SafeLoader):
    """Reads YAML, and refuses a mapping that names a key twice instead of keeping the last one."""


def _mapping(loader: yaml.SafeLoader, node: yaml.MappingNode, deep: bool = False) -> dict:
    seen = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in seen:
            raise LessonError(f"the key {key!r} appears twice, on line {key_node.start_mark.line + 1}")
        seen.add(key)
    return yaml.SafeLoader.construct_mapping(loader, node, deep)


_NoDuplicateKeys.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)


def _outline(path: Path) -> dict:
    """Reads course.yaml or a chapter.yaml."""
    try:
        return yaml.load(path.read_text(), Loader=_NoDuplicateKeys) or {}
    except LessonError as err:
        raise LessonError(f"{path}: {err}") from None


def load_course() -> Course:
    """Loads lessons/course.yaml and every chapter it lists."""
    outline = _outline(config.LESSONS_DIR / "course.yaml")
    course = Course(title=outline["title"])
    for entry in outline["tracks"]:
        track = Track(id=entry["id"], title=entry["title"], summary=entry.get("summary", ""))
        track.chapters = [load_chapter(chapter_id) for chapter_id in entry.get("chapters") or []]
        track.planned = [Planned(item["title"], item.get("summary", "")) for item in entry.get("planned") or []]
        course.tracks.append(track)
    for chapter in course.chapters:
        if not chapter.starts_from:
            continue
        try:
            chapter.before = course.chapter(chapter.starts_from)
        except KeyError:
            raise LessonError(f"{chapter.id}: starts from {chapter.starts_from!r}, which is not a chapter") from None
    for chapter in course.chapters:
        seen, current = set(), chapter
        while current:
            if current.id in seen:
                raise LessonError(f"{chapter.id}: the chain of starts_from loops")
            seen.add(current.id)
            current = current.before
    return course


def load_chapter(chapter_id: str) -> Chapter:
    """Loads one chapter on its own. load_course also links it to the chapter it starts from."""
    directory = config.LESSONS_DIR / chapter_id
    outline = _outline(directory / "chapter.yaml")
    missing = {"title", "summary", "steps"} - outline.keys()
    if missing:
        raise LessonError(f"{chapter_id}: chapter.yaml is missing {sorted(missing)}")
    reference = directory / "reference.md"
    chapter = Chapter(
        id=chapter_id,
        title=outline["title"],
        directory=directory,
        summary=outline["summary"],
        level=outline.get("level", ""),
        minutes=int(outline.get("minutes", 0)),
        starts_from=outline.get("starts_from") or "",
        needs_model=bool((outline.get("needs") or {}).get("model", False)),
        since=str(outline.get("since", "")),
        verified=str(outline.get("verified", "")),
        revision=int(outline.get("revision", 1)),
        uses=list(outline.get("uses") or []),
        reference=reference.read_text() if reference.is_file() else "",
    )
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
                chapter=chapter_id,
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
    if index > 0:
        return solution_state(chapter, index - 1, name)
    if chapter.before:
        # The chapter begins with the files as the chapter before it left them.
        return solution_state(chapter.before, len(chapter.before.steps) - 1, name)
    return None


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
