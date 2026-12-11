# Compatibility

| | Supported | Tested in CI |
|---|---|---|
| Python | 3.10+ | 3.10, 3.13 |
| `strands-agents[a2a]` | `>=1.68,<2` | 1.68 (with Python 3.10), the newest 1.x (with 3.13) |
| `mcp` | `>=1.23,<2.4` | the newest allowed |
| `boto3` (`[agentcore]`) | `>=1.40` | the newest |

## Strands internals

The `agent` module relies on parts of Strands that are not public:

- `strands.types._events`: `ToolInterruptEvent`, `ToolResultEvent`.
- `StrandsA2AExecutor._stream_agent` and `_handle_interrupt_result`.

A Strands change there needs a release of this package; that is why the Strands range has an upper bound and CI
tests both ends. Upstream changes that would remove the reliance: an `executor` argument on `A2AServer`, and public
tool-interrupt events.

## The wire format

`strands-a2a-hitl.input/v1` is versioned. A breaking change gets `/v2`, and both are read for one minor release.

## Versions

0.x: minor versions may change the API. Changes are listed in the
[changelog](https://github.com/mlops-pltf/strands-a2a-hitl/blob/main/CHANGELOG.md).
