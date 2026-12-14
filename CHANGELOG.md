# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/), and
versions follow [Semantic Versioning](https://semver.org/) (0.x: minor versions may change the API).

## [Unreleased]

## [0.1.0] - 2026-12-14

### Added

- Apache-2.0 license.
- Docs site (mkdocs-material, `docs/`): getting started, how it works, guides per module, deployment,
  compatibility; CI builds it with `--strict`.
- Project scaffold: packaging, CI (Python 3.10 and 3.13; Strands 1.68 and the newest 1.x).
- `contract`: the input-request wire format (`strands-a2a-hitl.input/v1`): `input_required`, `answered`,
  `declined`, `is_declined`, `input_request`.
- `client`: `questions()` and `answer_message()` for UIs and callers.
- `mcp`: `ask_user` / `add_ask_user`; `PeerConsultant` with signed, expiring resume handles and secret rotation;
  `HttpTransport`.
- `agent`: `PausableTool`, `PausableToolProvider`, `PausableMCPClient`, `pausable()`, `PausableA2AExecutor`,
  `PausableA2AServer` (`executor_class` to serve with a subclass of the executor).
- `agentcore`: `AgentCoreTransport` (one `runtimeSessionId` per consult).
- `PeerConsultant` lists the questions the user skipped (`declined`, with a note) in the peer's answer, so the
  agents above don't ask the user again (found in live testing: each agent up the chain re-asked).
- `ask_user` adds a `note` when the answer isn't one of the `options`, and its description and the skip notes say
  never to choose for the user (found in live testing: the model booked a size after a skip or an answer that
  didn't fit).

[Unreleased]: https://github.com/mlops-pltf/strands-a2a-hitl/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/mlops-pltf/strands-a2a-hitl/releases/tag/v0.1.0
