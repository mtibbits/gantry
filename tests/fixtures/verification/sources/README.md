# Sources of the recorded verification fixtures

Each `.xml` file in `tests/fixtures/verification/` that is not an inline test
string was recorded from a real run of a made-up suite here, then scrubbed
before it was first committed. No file here is collected by a test runner:
the pytest modules are not named `test_*.py`, the Node file is not named
`*.test.mjs`, and there is no `conftest.py` (one under `tests/` would load
into Gantry's own suite).

| Fixture | Source | Tool | Recorded with |
|---|---|---|---|
| `bats_suffix.xml` | `lamp.bats` | bats 1.14.0 | `bats --report-formatter junit --output . lamp.bats` (writes `report.xml`) |
| `node_shape.xml` | `lamp_node.mjs` | Node v24.20.0 | `node --test --test-reporter=junit --test-reporter-destination=out.xml lamp_node.mjs` |

Record in a scratch folder outside the repository, never in place.

**The scrub**, applied to the recording before `git add`:

- every `hostname` becomes `sample-host`;
- every `timestamp` becomes a fixed made-up value (`2026-01-19T08:05:00`
  for bats, which writes no zone);
- every `time` becomes `0`, and Node's `duration_ms` comment `0`;
- every failure's text, and its `message` and `failure` attributes, becomes
  `the lamp stayed dark` (a real failure names the machine's paths);
- Node's `file` attribute, an absolute path, becomes the bare file name.

Then check that the scrubbed file holds no absolute path, user name or host
name, and that `tests/test_samples.py::test_sample_results_are_scrubbed`
passes.
