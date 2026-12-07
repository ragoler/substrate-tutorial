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

"""Checks for the chapter "A front door for many users", one per step.

Each check tries the learner's frontdoor.py against a stand-in for kubectl,
which needs no cluster. Most also look at what the door did on the cluster.
"""

from __future__ import annotations

import time

from .. import cluster, config, modelaccess, workspace
from ..config import Settings
from ..localapp import FrontDoor, LocalAgentError
from . import Results, check
from .common import describe_reply, model_rule

_STARTS = "frontdoor.py starts and listens on the port in the PORT environment variable"
_RUNNING = "ACTOR_STATE_RUNNING"
_SUSPENDED = "ACTOR_STATE_SUSPENDED"


def _door_source(results: Results) -> bool:
    """Checks frontdoor.py exists and compiles. Returns False when later tests cannot run."""
    source = workspace.read_or_empty("frontdoor.py")
    if not results.expect("frontdoor.py exists", source.strip(), "Open frontdoor.py in the editor. This chapter's first step puts it there."):
        return False
    try:
        compile(source, "frontdoor.py", "exec")
    except SyntaxError as err:
        results.fail("frontdoor.py is valid Python", f"Line {err.lineno}: {err.msg}.")
        return False
    return True


def _calls(door: FrontDoor, *start: str) -> list[list[str]]:
    """The kubectl ate commands the door ran that begin with the given words."""
    return [call for call in door.calls if call[: len(start)] == list(start)]


def _has(call: list[str], flag: str, value: str) -> bool:
    return any(call[i] == flag and call[i + 1 : i + 2] == [value] for i in range(len(call))) or f"{flag}={value}" in call


def _tail(door: FrontDoor) -> str:
    """The last lines the door printed. A traceback ends with the error itself."""
    return "\n".join(door.output().strip().splitlines()[-6:]).replace(f"{config.WORKSPACE_DIR}/", "")


def _printed(door: FrontDoor, status: int) -> str:
    """What the door printed, for a request that got no answer or an error: usually a traceback."""
    return f"\nThe door printed, at the end:\n{_tail(door)}" if status in (0, 500) else ""


def _wait_until(done, seconds: float = 3.0) -> bool:
    """A process that was told to stop needs a moment. Returns whether `done()` came true in time."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if done():
            return True
        time.sleep(0.1)
    return bool(done())


def _user_actors() -> list[dict]:
    return [a for a in cluster.list_actors() if (a.get("metadata") or {}).get("name", "").startswith(config.USER_PREFIX)]


def _name(actor: dict) -> str:
    return (actor.get("metadata") or {}).get("name", "")


def _ready(actor: dict, settings: Settings) -> bool:
    """True for an actor that started from the course's tag and has a policy for the model."""
    from_tag = (actor.get("sourceTag") or {}).get("name") == config.TAG_NAME
    return bool(from_tag and model_rule(cluster.get_egress_policy(_name(actor)), modelaccess.resolve(settings).host))


@check("one_program_in_front")
def one_program_in_front(settings: Settings) -> Results:
    results = Results()
    if not _door_source(results):
        return results
    new, known = f"{config.USER_PREFIX}newcomer", f"{config.USER_PREFIX}regular"
    try:
        with FrontDoor(actors={known: _SUSPENDED}) as door:
            status, body = door.request("POST", "/chat/newcomer", {"message": "hello"})
            if not results.expect(
                "A new user's first message is answered by an actor of their own",
                status == 200 and isinstance(body, dict) and new in str(body.get("reply")),
                describe_reply(status, body) + "\nensure_actor() must create the actor and return True.",
            ):
                return results
            created = _calls(door, "create", "actor", new)
            results.expect(
                "The door creates that actor from TEMPLATE, starting from TAG",
                len(created) == 1 and _has(created[0], "--template", config.TEMPLATE_V5) and _has(created[0], "--tag", config.TAG_NAME),
                f"It ran: {[' '.join(call) for call in created] or 'no create actor command'}.",
            )
            policies = _calls(door, "create", "egress-policy", new)
            results.expect(
                "It gives the new actor the egress policy in POLICY_FILE",
                len(policies) == 1 and _has(policies[0], "-f", "egress-policy.yaml"),
                f"It ran: {[' '.join(call) for call in policies] or 'no create egress-policy command'}.",
            )
            # An actor the door has not heard of, made by another program since it started.
            late = f"{config.USER_PREFIX}latecomer"
            door.add_actor(late)
            status, body = door.request("POST", "/chat/latecomer", {"message": "hello"})
            results.expect(
                "A user who already has an actor is answered without a new one being made",
                status == 200 and _calls(door, "get", "actor", late) and not _calls(door, "create", "actor", late),
                describe_reply(status, body) + f"\nIt ran: {[' '.join(call) for call in door.calls if late in call]}.\n"
                "Ask Substrate whether the actor exists first, and return True when it does.",
            )
            # The stand-in refuses to make an actor, or a policy, whose name ends in a certain way.
            unmade = f"{config.USER_PREFIX}refusedactor"
            status, body = door.request("POST", "/chat/refusedactor", {"message": "hello"})
            results.expect(
                "When the actor cannot be created, the door says so, and gives it no policy",
                status == 502 and not _calls(door, "create", "egress-policy", unmade),
                describe_reply(status, body) + "\nensure_actor() must return False when the create did not work.",
            )
            shut_in = f"{config.USER_PREFIX}refusedpolicy"
            status, body = door.request("POST", "/chat/refusedpolicy", {"message": "hello"})
            results.expect(
                "When the policy cannot be created, the door says so, and deletes the actor again",
                status == 502 and _calls(door, "delete", "actor", shut_in) and shut_in not in door.actors,
                describe_reply(status, body) + f"\nIt ran: {[' '.join(call) for call in door.calls if shut_in in call]}.\n"
                "An actor without a policy cannot reach the model. Delete it, and return False.",
            )
    except LocalAgentError as err:
        results.fail(_STARTS, str(err))
        return results
    ready = [a for a in _user_actors() if _ready(a, settings)]
    results.expect(
        f"On your cluster, the door has made an actor for a user, from the tag {config.TAG_NAME} and with a policy",
        ready,
        f"No actor named {config.USER_PREFIX}NAME is like that yet. Start the door with python3 frontdoor.py and send a message as a user.",
    )
    return results


@check("an_actor_per_user")
def an_actor_per_user(settings: Settings) -> Results:
    results = Results()
    actors = _user_actors()
    results.expect(
        "At least three users have an actor on your cluster",
        len(actors) >= 3,
        f"Found {len(actors)}: {', '.join(_name(a) for a in actors) or 'none'}. Send a message as another user.",
    )
    unready = [_name(a) for a in actors if not _ready(a, settings)]
    results.expect(
        f"Every one of them started from the tag {config.TAG_NAME} and has its own egress policy",
        actors and not unready,
        f"Not like that: {', '.join(unready) or 'there are none yet'}. An actor made by hand may be in the way: delete it and let the door make it.",
    )
    return results


@check("suspend_the_idle")
def suspend_the_idle(settings: Settings) -> Results:
    results = Results()
    if not _door_source(results):
        return results
    busy, idle = f"{config.USER_PREFIX}busy", f"{config.USER_PREFIX}idle"
    # The stand-in refuses to suspend an actor whose name ends this way.
    stuck = f"{config.USER_PREFIX}refusedsuspend"
    try:
        # All three actors are running when the door starts. One user keeps talking.
        with FrontDoor(actors={busy: _RUNNING, idle: _RUNNING, stuck: _RUNNING}, idle_seconds=1.5) as door:
            deadline = time.monotonic() + 3.5
            while time.monotonic() < deadline:
                door.request("POST", "/chat/busy", {"message": "still here"})
                time.sleep(0.4)
            if not results.expect(
                "The door suspends an actor whose user has been quiet for IDLE_SECONDS",
                _calls(door, "suspend", "actor", idle),
                "It ran no suspend for the quiet user's actor. Write suspend_idle().",
            ):
                return results
            results.expect(
                "It leaves alone an actor whose user keeps talking",
                not _calls(door, "suspend", "actor", busy),
                "It suspended the busy user's actor too. Compare the time since last_used with IDLE_SECONDS.",
            )
            results.expect(
                "It suspends an idle actor once, not every time it looks",
                len(_calls(door, "suspend", "actor", idle)) == 1,
                f"It suspended the same actor {len(_calls(door, 'suspend', 'actor', idle))} times. Set awake to False after a suspend that worked.",
            )
            door.request("POST", "/chat/idle", {"message": "back again"})
            # Longer than IDLE_SECONDS by enough for a slow machine: each look now also runs one refused suspend.
            time.sleep(3.0)
            results.expect(
                "An actor that was woken again is suspended again when its user goes quiet",
                len(_calls(door, "suspend", "actor", idle)) == 2,
                f"After the quiet user came back and left, the door had run {len(_calls(door, 'suspend', 'actor', idle))} suspends for their actor.",
            )
            tries = len(_calls(door, "suspend", "actor", stuck))
            results.expect(
                "An actor whose suspend failed still counts as awake, and the door tries again",
                tries >= 2,
                f"Substrate refused to suspend one actor, and the door tried {tries} time{'' if tries == 1 else 's'}. "
                "It took the actor for suspended, so the actor keeps its room on the worker and nothing puts it away. "
                "Set awake to False only when ate() says the suspend worked.",
            )
    except LocalAgentError as err:
        results.fail(_STARTS, str(err))
        return results
    slept = [a for a in _user_actors() if cluster.actor_state(a) == _SUSPENDED and cluster.actor_has_own_snapshot(a)]
    results.expect(
        "On your cluster, a user's actor has been suspended",
        slept,
        "None has yet. Start the door again with python3 frontdoor.py, wait half a minute, and look at kubectl ate get actors.",
    )
    return results


@check("leave_nothing_behind")
def leave_nothing_behind(settings: Settings) -> Results:
    results = Results()
    if not _door_source(results):
        return results
    asleep, woken = f"{config.USER_PREFIX}asleep", f"{config.USER_PREFIX}woken"
    try:
        with FrontDoor(actors={asleep: _SUSPENDED, woken: _SUSPENDED}, idle_seconds=60) as door:
            door.request("POST", "/chat/woken", {"message": "hello"})
            closed = door.stop()
            durable = [call for call in _calls(door, "suspend", "actor", woken) if "--mode=sync" in call or _has(call, "--mode", "sync")]
            if not results.expect(
                "When the door stops, it suspends the actors it woke, with --mode=sync",
                closed and durable,
                f"It ran: {[' '.join(call) for call in _calls(door, 'suspend')] or 'no suspend command'}. Write close().",
            ):
                return results
            results.expect(
                "It does not suspend an actor that was asleep all along",
                not _calls(door, "suspend", "actor", asleep),
                "It suspended an actor that was not awake.",
            )
            results.expect(
                "It stops the proxies it opened, and ends without an error",
                not door.left_open and "Traceback" not in door.output(),
                (f"A proxy was still running after the door closed, for: {', '.join(door.left_open)}.\n" if door.left_open else "")
                + f"The door printed, at the end:\n{_tail(door)}\n"
                "The lines below \"The plumbing\" stop the proxies when the door closes. If you changed them, "
                "press \"Reset this step's files\" and write your functions again.",
            )
        with FrontDoor(actors={asleep: _SUSPENDED, woken: _SUSPENDED}, idle_seconds=60) as door:
            door.request("POST", "/chat/woken", {"message": "hello"})
            status, body = door.request("DELETE", "/users/woken")
            results.expect(
                "DELETE /users/NAME deletes that user's actor",
                status == 200 and _calls(door, "delete", "actor", woken) and woken not in door.actors,
                describe_reply(status, body) + _printed(door, status) + "\nWrite forget().",
            )
            results.expect(
                "It also stops the proxy that led to that actor",
                _wait_until(lambda: woken not in door.open_proxies()),
                "The proxy the door opened for that user is still running. After a delete that worked, stop it "
                "with entry[\"proxy\"].terminate().",
            )
            status, body = door.request("GET", "/users")
            listed = [user.get("user") for user in body.get("users", [])] if isinstance(body, dict) else None
            results.expect("The door no longer lists that user", listed == ["asleep"], describe_reply(status, body))
            # This user's actor exists, but the door has not opened a proxy to it since it started.
            status, body = door.request("DELETE", "/users/asleep")
            results.expect(
                "DELETE also works for a user the door has not talked to since it started",
                status == 200 and _calls(door, "delete", "actor", asleep) and asleep not in door.actors,
                describe_reply(status, body) + _printed(door, status)
                + "\nSuch a user has no proxy: entry[\"proxy\"] is None. Stop the proxy only if there is one.",
            )
            status, body = door.request("DELETE", "/users/nobody")
            results.expect("DELETE for a user the door does not know answers 404", status == 404, describe_reply(status, body))
            # The stand-in refuses to delete an actor whose name ends in a certain way.
            made, answer = door.request("POST", "/chat/refuseddelete", {"message": "hello"})
            status, body = door.request("DELETE", "/users/refuseddelete")
            status2, listed = door.request("GET", "/users")
            still = isinstance(listed, dict) and "refuseddelete" in [user.get("user") for user in listed.get("users", [])]
            results.expect(
                "A user whose actor could not be deleted is not forgotten",
                made == 200 and status == 502 and still,
                (describe_reply(status, body) if made == 200 else "The door could not serve a new user: " + describe_reply(made, answer))
                + "\nforget() must return False, and keep the user, when the delete did not work.",
            )
    except LocalAgentError as err:
        results.fail(_STARTS, str(err))
    return results
