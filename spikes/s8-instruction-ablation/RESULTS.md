# S8: Results

Pre-registration: [`PREREGISTRATION.md`](PREREGISTRATION.md). Probe hashes are recorded here **before the first scored run**.

## Probe hashes (SHA-256, recorded 2026-12-14 before the first scored run)

| File | SHA-256 |
|---|---|
| `probes/audit.py` | `2abe3f690b321a183804c0aca6986f448723ea1603097db0a93a1fefee78ce29` |
| `probes/fixture_t2.py` | `2d1c124679bff8582390438913bdb464dea535d85be51f5e5dddd0764bcd2f24` |
| `probes/judge.py` | `d96a91308f5e4e97c519f2d3938767bdf8a5c90cbd574d61d4d3287a40ead99c` |
| `probes/mutants.py` | `6295ff4ea47025ad0d610b56a5f64d72b45759cf5bba2538181b7c8cc46cba3d` |
| `probes/probe_t1.py` | `f7215149fbe41127929ffa639e892d17e90154a2de37e9ec26e91d907f44a87e` |
| `probes/probe_t2.py` | `f3c631fa3661f1cb388959cab5d8a49a715b5ecce12f1e505099045401298b19` |
| `probes/score.py` | `419321948e00a63771dd249128cfbc0d6af5d75d047020bbdc4c32ed9a8c534b` |
| `harness/build_conditions.py` | `e2ebf50d403b2ebc98b1eaf3ab14a0bd397a9bb8436d7b614ce2c986cdeceba5` |
| `harness/run.py` | `ee9e2a885766be7f089cf2140aa9e2d190024ea394f1649796280bb8986f2f34` |
| T2 fixture tree (`logs/fixture_t2`, sorted file hashes, hashed) | `d33e9674f44b51396761998fd05e96f8f079265c9bb66907b88cf28af980726c` |

## Setup as run

- Condition base: `564d6ee`. `git ls-tree` comparison between condition repos: only `.md` files differ. `make lint` and `make test` pass in A, B and C (357 passed, 2 skipped).
- Agent: Claude Code 2.1.345 (the desktop app's bundled CLI), `--model opus`, which resolves to `claude-opus-5-5`. The installed npm CLI 2.1.110 resolves `opus` to an older model and refuses `claude-opus-5-5`, so the bundled CLI is used. Judge: same CLI, `--model sonnet` → `claude-sonnet-5-5`.
- Isolation: clean environment (`HOME`, `PATH`, `USER`, `TMPDIR` only), `--setting-sources project`, auto-memory off, `--strict-mcp-config` with no servers, `--no-session-persistence`. Run directories are `~/s8-runs/<random hex>`; the session scratchpad cannot be used because the CLI refuses to load any `CLAUDE.md` inside it.
- Pilots (unscored): in A, B and C the init event shows `claude-opus-5-5`, no memory paths, no MCP servers and only built-in skills/plugins, identical across conditions; asked without tools, the agent quoted exactly its own condition's `CLAUDE.md` and `AGENTS.md`.
- Probe validation before hashing: a hand-written correct solution scores T1 7/8 and T2 6/8 (both lost the lint point to lint errors in the hand-written code); a deliberately wrong one scores T1 3/8, T2 0/8 with one hard violation.
