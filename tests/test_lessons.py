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
    return config.lesson_variables(_variables.settings, {"v1": "r/chat-agent@sha256:1", "v2": "r/chat-agent@sha256:2"})


def test_every_step_names_a_registered_check():
    chapter = lessons.load_chapter()
    assert len(chapter.exercises) == 14
    for step in chapter.exercises:
        assert step.check in checks.names(), step.id
    # The chapter ends with a page to read, which has no check.
    assert [step.id for step in chapter.steps if step.is_page] == ["15-what-you-learned"]
    assert chapter.steps[-1].is_page


def test_every_step_renders_with_known_variables():
    chapter = lessons.load_chapter()
    for step in chapter.steps:
        html = lessons.render(step, _variables())
        assert "{{" not in html.replace("{{index .RepoDigests 0}}", ""), step.id
        assert "#if" not in html and "/if" not in html, step.id
        for hint in step.hints:
            lessons.substitute(hint, _variables())


def test_every_listed_file_has_a_start_and_a_solution():
    chapter = lessons.load_chapter()
    for step in chapter.steps:
        for name in step.files:
            assert lessons.learner_file(chapter, step.index, name, "solution", _variables()) is not None, (step.id, name)


def test_files_carry_over_between_steps():
    chapter = lessons.load_chapter()
    step = chapter.step("05-package-it")
    carried = lessons.start_state(chapter, step.index, "agent.py")
    assert carried == lessons.solution_state(chapter, step.index - 1, "agent.py")


def test_learner_files_have_no_license_header_and_parse():
    chapter = lessons.load_chapter()
    for step in chapter.steps:
        for name in step.files:
            for kind in ("start", "solution"):
                text = lessons.learner_file(chapter, step.index, name, kind, _variables())
                if text is None:
                    continue
                assert "Copyright" not in text, (step.id, name, kind)
                if name.endswith(".yaml") and kind == "solution":
                    list(yaml.safe_load_all(text))
                if name.endswith(".py"):
                    compile(text, name, "exec")


def test_every_console_command_in_the_lessons_is_accepted_by_the_console():
    import re

    from tutor import runner

    chapter = lessons.load_chapter()
    commands = 0
    for step in chapter.steps:
        text = lessons.substitute(step.body, _variables())
        for block in re.findall(r"```console\n(.*?)```", text, flags=re.S):
            for line in block.strip().splitlines():
                runner.parse(line)
                commands += 1
    assert commands > 50
