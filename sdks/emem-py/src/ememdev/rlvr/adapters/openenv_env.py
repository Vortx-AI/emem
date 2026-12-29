"""A replay pack as an OpenEnv environment.

Written against openenv-core 0.3.0 (PyPI, 11 May 2026), whose own page
says it is experimental and its APIs may change: an `Environment` with
`reset(seed, episode_id, **kwargs)`, `step(action, timeout_s, **kwargs)`
and a `state` property, and pydantic `Action`, `Observation` (`done`,
`reward`, `metadata`) and `State` (`episode_id`, `step_count`) from
`openenv.core.env_server`. One episode is one task: `reset` shows the task
and the readings its bound admits, and `step` takes the reply and returns
`done=True` with the reward of `rlvr_replay_reward@1`, computed from the
pack, never by a model.

    from ememdev.rlvr.adapters.openenv_env import create_app
    app = create_app("pack/", split="train")      # FastAPI app: use /ws
    # uvicorn module:app --port 8000

Needs openenv-core (Python 3.10 or later); ememdev does not depend on it.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from ..desk import Desk, DeskEnv
from ..pack import Pack
from .core import PackEnv

__all__ = ["create_app", "create_desk_app", "make_desk_environment", "make_environment"]


def make_environment(pack: Any, split: Optional[str] = "train", usual: bool = False, cite: bool = False) -> Tuple[type, type, type]:
    """The Environment, Action and Observation classes over `pack`. The
    Environment class takes no arguments, as `create_app` needs a factory."""
    from openenv.core.env_server.interfaces import Environment
    from openenv.core.env_server.types import Action, Observation, State

    p = pack if isinstance(pack, Pack) else Pack(pack)

    class EmemForecast(Action):
        """The policy's reply: text, read by a fixed rule, or a forecast
        value ({"quantiles": [...]}, {"probability": p} or "abstain")."""

        text: str = ""
        forecast: Optional[Any] = None

    class EmemReplayObservation(Observation):
        task: str = ""
        prompt: str = ""
        view: Dict[str, Any] = {}
        status: str = ""

    class EmemReplayEnvironment(Environment):
        SUPPORTS_CONCURRENT_SESSIONS = True

        def __init__(self) -> None:
            super().__init__()
            self._core = PackEnv(p, split=split, usual=usual, cite=cite)
            self._state = State(episode_id=None, step_count=0)

        def reset(self, seed: Optional[int] = None, episode_id: Optional[str] = None, **kwargs: Any) -> Any:
            obs = self._core.reset(seed=seed, task=kwargs.get("task"))
            self._state = State(episode_id=episode_id or obs["task"], step_count=0)
            prompt = obs.pop("prompt")
            return EmemReplayObservation(
                done=False,
                reward=None,
                task=obs["task"],
                prompt=prompt,
                view=obs,
                status="open",
                metadata={"split": split, "recipe": "rlvr_replay_reward@1"},
            )

        def step(self, action: Any, timeout_s: Optional[float] = None, **kwargs: Any) -> Any:
            task = self._core.current
            reply = action.forecast if action.forecast is not None else action.text
            r = self._core.step(reply)
            self._state.step_count += 1
            return EmemReplayObservation(
                done=True,
                reward=r.reward,
                task=task or "",
                prompt="",
                view={},
                status=r.status,
                metadata={
                    "forecast": r.forecast,
                    "score": r.score,
                    "reference_score": r.reference_score,
                    "why": r.why,
                    **({"grounded": r.grounded} if cite else {}),
                    "answer_rule": r.answer_rule,
                    "recipe": "rlvr_replay_reward@1",
                },
            )

        @property
        def state(self) -> Any:
            return self._state

    return EmemReplayEnvironment, EmemForecast, EmemReplayObservation


def create_app(pack: Any, split: Optional[str] = "train", env_name: str = "emem_replay", usual: bool = False, cite: bool = False) -> Any:
    """A FastAPI app serving the environment with OpenEnv's own server. Use
    its WebSocket (`/ws`, as OpenEnv's client does): with openenv-core 0.3.0
    the plain HTTP `/step` makes a new environment for each request, so it
    answers "step before reset"."""
    from openenv.core.env_server.http_server import create_app as _create_app

    env, action, observation = make_environment(pack, split, usual, cite)
    return _create_app(env, action, observation, env_name=env_name)


def make_desk_environment(desk: Any = None, family: str = "watch", split: str = "train") -> Tuple[type, type, type]:
    """The Environment, Action and Observation classes over the desk tasks
    (`ememdev.rlvr.desk`). An episode has many steps: each observation holds
    the next message, and the last one holds `done` and the pay."""
    from openenv.core.env_server.interfaces import Environment
    from openenv.core.env_server.types import Action, Observation, State

    d = desk if isinstance(desk, Desk) else Desk(desk)

    class EmemDeskReply(Action):
        """The policy's reply: text that holds one JSON object."""

        text: str = ""

    class EmemDeskObservation(Observation):
        task: str = ""
        system: str = ""
        message: str = ""

    class EmemDeskEnvironment(Environment):
        SUPPORTS_CONCURRENT_SESSIONS = True

        def __init__(self) -> None:
            super().__init__()
            self._core = DeskEnv(d, family, split)
            self._state = State(episode_id=None, step_count=0)

        def reset(self, seed: Optional[int] = None, episode_id: Optional[str] = None, **kwargs: Any) -> Any:
            t = self._core.reset(seed=seed, task=kwargs.get("task"))
            self._state = State(episode_id=episode_id or t.task, step_count=0)
            return EmemDeskObservation(
                done=False, reward=None, task=t.task, system=self._core.system, message=t.message, metadata=t.info
            )

        def step(self, action: Any, timeout_s: Optional[float] = None, **kwargs: Any) -> Any:
            t = self._core.step(action.text)
            self._state.step_count += 1
            return EmemDeskObservation(done=t.done, reward=t.pay, task=t.task, message=t.message, metadata=t.info)

        @property
        def state(self) -> Any:
            return self._state

    return EmemDeskEnvironment, EmemDeskReply, EmemDeskObservation


def create_desk_app(desk: Any = None, family: str = "watch", split: str = "train") -> Any:
    """A FastAPI app over the desk tasks with OpenEnv's own server. Use its
    WebSocket: plain HTTP makes a new environment for each request."""
    from openenv.core.env_server.http_server import create_app as _create_app

    env, action, observation = make_desk_environment(desk, family, split)
    return _create_app(env, action, observation, env_name=f"emem_desk_{family}")
