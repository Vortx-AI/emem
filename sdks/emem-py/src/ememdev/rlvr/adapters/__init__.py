"""A replay pack in the formats RL and evaluation stacks take.

- `core.PackEnv`: one task per episode, Gymnasium-style `reset` / `step`,
  scored by `rlvr_replay_reward@1` from the pack (no model judges);
- `openenv_env`: an OpenEnv `Environment` (openenv-core 0.3.0, which calls
  itself experimental);
- `verifiers_env`: rows and an async reward for Prime Intellect's
  `verifiers` (0.4.x moved its API to `verifiers.v1`; only this thin part);
- `inspect_task`: a UK AISI Inspect task whose scorer calls the pack's
  recipe (inspect-ai 0.3.293).

Each framework is imported only when its adapter is called, so none is a
dependency of ememdev. A reply that does not parse scores as a malformed
forecast (-1), so a policy cannot earn an abstention's 0 by writing text
that does not parse; to abstain, a policy answers `abstain`.
"""

from .core import PackEnv, StepResult, score_reply

__all__ = ["PackEnv", "StepResult", "score_reply"]
