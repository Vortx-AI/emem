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
    app = create_app("pack/", split="train")      # FastAPI app: /ws, /reset, /step
    # uvicorn module:app --port 8000

Needs openenv-core (Python 3.10 or later); ememdev does not depend on it.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from ..pack import Pack
from .core import PackEnv

__all__ = ["make_environment", "create_app"]


def make_environment(pack: Any, split: Optional[str] = "train") -> Tuple[type, type, type]:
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
            self._core = PackEnv(p, split=split)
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
                    "recipe": "rlvr_replay_reward@1",
                },
            )

        @property
        def state(self) -> Any:
            return self._state

    return EmemReplayEnvironment, EmemForecast, EmemReplayObservation


def create_app(pack: Any, split: Optional[str] = "train", env_name: str = "emem_replay") -> Any:
    """A FastAPI app serving the environment with OpenEnv's own server."""
    from openenv.core.env_server.http_server import create_app as _create_app

    env, action, observation = make_environment(pack, split)
    return _create_app(env, action, observation, env_name=env_name)
