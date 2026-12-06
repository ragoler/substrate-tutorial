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


"""The lessons load, and every step is wired to a check and to its files."""

import yaml

from tutor import checks, config, lessons


import pytest

MODES = ["api-key", "vertex"]


@pytest.fixture(autouse=True, params=MODES)
def mode(request):
    """Every test in this file runs once per way of reaching Gemini."""
    _variables.settings = config.Settings(model_access=request.param, vertex_project="a-project")
    return request.param


def _variables():
    return config.lesson_variables(_variables.settings, {tag: f"r/chat-agent@sha256:{tag[1:]}" for tag in config.IMAGE_TAGS})


def _chapters():
    return lessons.load_course().chapters


def test_the_course_lists_its_chapters_in_tracks():
    course = lessons.load_course()
    assert [track.id for track in course.tracks] == ["build", "operate", "secure"]
    assert [chapter.id for chapter in course.chapters] == [
        "your-first-actor",
        "a-real-model",
        "state-that-lasts",
        "save-points-and-copies",
        "a-front-door",
    ]
    assert [len(chapter.exercises) for chapter in course.chapters] == [10, 4, 5, 5, 4]
    first, model = course.chapters[:2]
    assert first.before is None and model.before is first and model.lineage == [first, model]
    # Each chapter starts from the one before it, and every one after the first needs a model.
    assert course.chapters[-1].lineage == course.chapters
    assert [chapter.needs_model for chapter in course.chapters] == [False, True, True, True, True]
    for chapter in course.chapters:
        assert chapter.summary and chapter.level and chapter.minutes and chapter.since and chapter.verified and chapter.uses
    # Chapters that do not exist yet are listed, so the map can show what is coming.
    assert sum(len(track.planned) for track in course.tracks) == 4


def test_a_step_is_found_by_its_key_and_by_its_old_id():
    course = lessons.load_course()
    chapter, step = course.step("a-real-model/03-egress-policy")
    assert chapter.id == "a-real-model" and step.key == "a-real-model/03-egress-policy"
    # Before chapters existed the same step was "13-egress-policy".
    assert course.key_of_old_id("13-egress-policy") == step.key
    assert course.key_of_old_id("01-meet-the-cluster") == "your-first-actor/01-meet-the-cluster"
    assert course.key_of_old_id("15-what-you-learned") == "a-real-model/05-what-you-learned"
    assert course.key_of_old_id("99-gone") is None


def test_a_key_named_twice_in_a_chapter_file_is_an_error(tmp_path, monkeypatch):
    chapter = tmp_path / "broken"
    chapter.mkdir()
    (chapter / "chapter.yaml").write_text("title: One\nsummary: s\nsteps: []\ntitle: Two\n")
    monkeypatch.setattr(config, "LESSONS_DIR", tmp_path)
    with pytest.raises(lessons.LessonError, match="'title' appears twice, on line 4"):
        lessons.load_chapter("broken")


def test_every_check_is_registered_without_help_from_another_import():
    # In this process another test may already have imported a module of checks.
    import subprocess
    import sys

    script = (
        "from tutor import checks, lessons\n"
        "wanted = {s.check for c in lessons.load_course().chapters for s in c.exercises}\n"
        "print(sorted(wanted - checks.names()))"
    )
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, cwd=config.REPO_ROOT)
    assert result.returncode == 0 and result.stdout.strip() == "[]", result.stdout + result.stderr


def test_a_step_of_a_later_chapter_is_not_taken_for_an_old_one():
    course = lessons.load_course()
    later = lessons.Chapter(id="later", title="Later", directory=config.LESSONS_DIR)
    later.steps = [
        lessons.Step("01-worker-pool", 0, "t", "p", "s", [], "c", [], "", chapter="later"),
        lessons.Step("02-what-you-learned", 1, "t", "p", "s", [], "", [], "", chapter="later"),
    ]
    course.tracks[-1].chapters.append(later)
    assert course.key_of_old_id("06-worker-pool") == "your-first-actor/06-worker-pool"
    assert course.key_of_old_id("15-what-you-learned") == "a-real-model/05-what-you-learned"


def _write_course(root, chapters):
    """A course of empty chapters under root. chapters maps a chapter id to the id it starts from."""
    root.mkdir(exist_ok=True)
    listed = "".join(f"      - {name}\n" for name in chapters)
    (root / "course.yaml").write_text(f"title: T\ntracks:\n  - id: one\n    title: One\n    chapters:\n{listed}")
    for name, before in chapters.items():
        (root / name).mkdir(exist_ok=True)
        (root / name / "chapter.yaml").write_text(f"title: {name}\nsummary: s\nsteps: []\nstarts_from: '{before}'\n")


def test_a_chapter_must_start_from_one_that_exists_and_not_in_a_circle(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LESSONS_DIR", tmp_path)
    _write_course(tmp_path, {"a": "", "b": "a"})
    assert lessons.load_course().chapter("b").before.id == "a"
    _write_course(tmp_path, {"a": "", "b": "missing"})
    with pytest.raises(lessons.LessonError, match="starts from 'missing', which is not a chapter"):
        lessons.load_course()
    _write_course(tmp_path, {"a": "b", "b": "a"})
    with pytest.raises(lessons.LessonError, match="loops"):
        lessons.load_course()


def test_every_step_names_a_registered_check():
    for chapter in _chapters():
        for step in chapter.exercises:
            assert step.check in checks.names(), step.key
        # Every chapter ends with a page to read, which has no check.
        assert [step.id for step in chapter.steps if step.is_page] == [chapter.steps[-1].id]


def test_every_chapter_has_a_reference_for_the_tutor():
    for chapter in _chapters():
        text = lessons.substitute(chapter.reference, _variables())
        assert "Commands" in text and "{{" not in text.replace("{{index .RepoDigests 0}}", ""), chapter.id


def test_every_step_renders_with_known_variables():
    for chapter in _chapters():
        for step in chapter.steps:
            html = lessons.render(step, _variables())
            assert "{{" not in html.replace("{{index .RepoDigests 0}}", ""), step.key
            assert "#if" not in html and "/if" not in html, step.key
            for hint in step.hints:
                shown = lessons.render_markdown(lessons.substitute(hint, _variables()))
                assert "{{" not in shown.replace("{{index .RepoDigests 0}}", ""), (step.key, hint)
                assert "#if" not in shown and "/if" not in shown, (step.key, hint)


def test_every_listed_file_has_a_start_and_a_solution():
    for chapter in _chapters():
        for step in chapter.steps:
            for name in step.files:
                # Without a start the editor would open a file that does not exist.
                for kind in ("start", "solution"):
                    assert lessons.learner_file(chapter, step.index, name, kind, _variables()) is not None, (step.key, name, kind)


def test_every_file_under_a_lesson_starts_with_the_license_header():
    """The learner's copy has no header, so the test above cannot tell whether the file in the repository has one."""
    header = (config.REPO_ROOT / "boilerplate" / "py.txt").read_text().splitlines()
    files = sorted(config.LESSONS_DIR.glob("*/files/*/*/*"))
    assert len(files) > 30
    for path in files:
        assert path.read_text().splitlines()[: len(header)] == header, path.relative_to(config.LESSONS_DIR)
        # What the learner gets is the file without it.
        assert "Copyright" not in lessons.strip_license(path.read_text()), path.relative_to(config.LESSONS_DIR)


def test_a_step_that_only_runs_the_agent_on_this_machine_needs_no_cluster():
    """Such a step must open without a cluster, and a broken cluster must not be blamed for a mistake in it."""
    from tutor import checks
    from tutor.checks import state_that_lasts, your_first_actor

    local = {
        your_first_actor.write_the_agent,
        your_first_actor.give_it_a_memory,
        your_first_actor.ready_endpoint,
        state_that_lasts.notes_in_a_file,
        state_that_lasts.keep_the_conversation,
    }
    checks.names()
    for chapter in _chapters():
        for step in chapter.steps:
            if step.is_page:
                assert step.needs_cluster is False, step.key
            else:
                assert step.needs_cluster is (checks._registry[step.check] not in local), step.key


def test_files_carry_over_between_steps():
    chapter, step = lessons.load_course().step("your-first-actor/05-package-it")
    carried = lessons.start_state(chapter, step.index, "agent.py")
    assert carried == lessons.solution_state(chapter, step.index - 1, "agent.py")


def test_files_carry_over_from_the_chapter_a_chapter_starts_from():
    course = lessons.load_course()
    first, model = course.chapters[:2]
    # "A real model" opens agent.py and the Dockerfile as "Your first actor" left them:
    # the last version of each that the first chapter's steps hold.
    files = first.directory / "files"
    assert lessons.start_state(model, 0, "agent.py") == (files / "04-ready-endpoint" / "solution" / "agent.py").read_text()
    assert lessons.start_state(model, 0, "Dockerfile") == (files / "05-package-it" / "solution" / "Dockerfile").read_text()
    # A chapter loaded on its own does not know the chapter before it.
    assert lessons.start_state(lessons.load_chapter("a-real-model"), 0, "agent.py") is None


def test_learner_files_have_no_license_header_and_parse():
    for chapter in _chapters():
        for step in chapter.steps:
            for name in step.files:
                for kind in ("start", "solution"):
                    text = lessons.learner_file(chapter, step.index, name, kind, _variables())
                    if text is None:
                        continue
                    assert "Copyright" not in text, (step.key, name, kind)
                    if name.endswith(".yaml") and kind == "solution":
                        list(yaml.safe_load_all(text))
                    if name.endswith(".py"):
                        compile(text, name, "exec")


def test_every_console_command_in_the_lessons_is_accepted_by_the_console():
    import re

    from tutor import runner

    commands = 0
    for chapter in _chapters():
        for step in chapter.steps:
            text = lessons.substitute(step.body, _variables())
            for block in re.findall(r"```console\n(.*?)```", text, flags=re.S):
                for line in block.strip().splitlines():
                    runner.parse(line)
                    commands += 1
    assert commands > 50
