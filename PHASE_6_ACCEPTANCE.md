# Phase 6 acceptance — architecture and ecosystem foundation

Implemented as the architecture milestone that does not require selecting or
claiming support for unvalidated radio hardware:

- Typed, dependency-free domain values for calls, channels, jobs, users, and
  audit events.
- Capture plugin API version 1, declared capabilities, deterministic discovery,
  and explicit configuration/runtime error contracts.
- A packaged SDRTrunk fixture pack and offline conformance runner, so the
  supported fallback can be validated without live hardware.
- An operating-system-neutral native capture lifecycle and event boundary for
  device description, start/stop, metadata, audio, call segmentation, and
  source errors.
- The production watch and batch paths now consume plugin discovery rather than
  reaching through the plugin abstraction to glob files themselves.

Deliberately deferred because the roadmap requires concrete deployment input:

- A Windows native-capture proof of concept and parity measurements. No SDR
  device and radio protocol have been selected, and decoder/codec licensing has
  not been resolved; claiming native support now would be unsafe.
- Linux/macOS ports, appliance images, and optional ecosystem integrations.
- A wholesale Flask blueprint or JavaScript build-system rewrite. These remain
  incremental refactors and are not prerequisites for the independently
  testable capture boundary delivered here.

Verification: `python -m pytest`, `python -m ruff check .`, `python -m mypy`,
and `python -m build`.
