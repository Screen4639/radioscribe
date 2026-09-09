# Phase 7 NC-0/NC-1 acceptance

Status: foundation implemented; production native capture remains gated  
Date: 2026-08-28

Implemented without changing the live `config.yaml`, capture process, database,
or recordings:

- controlled decision, third-party dependency, and protocol-clearance records;
- ADRs for the service boundary and simulator transport;
- capture protocol v2 commands and events with strict version, type, size,
  timestamp, audio, and metadata validation;
- sequence replay suppression and rejection of conflicting duplicates,
  backwards events, and unannounced service-instance replacement;
- a deterministic hardware-free service simulator;
- a supervised local JSON-lines subprocess transport with bounded receive
  timeouts, heartbeat freshness checks, clean EOF shutdown, and forced
  terminate/kill fallback;
- bounded call assembly with atomic publication of completed audio artifacts;
- a backward-compatible `capture.mode` switch whose default is `file` and
  whose explicit `native_simulator` test mode never launches SDRTrunk;
- simulator events routed through the real monitoring-group decision and
  SQLite transcription-queue boundary without relying on a filename parser;
- compatibility for the Phase 6 API v1 `CaptureEvent` constructor;
- tests for round trips, malformed/oversized input, protocol incompatibility,
  replay, ordering, instance replacement, orphan audio, bounded call size, and
  simulator-to-artifact flow.

Not implemented or claimed:

- SDR enumeration, device control, IQ sampling, DSP, demodulation, decoding,
  trunk following, or live native transcription;
- a production IPC transport or native-service implementation language;
- any cleared decoder/codec distribution;
- a production native service transport, heartbeat supervisor, or live DSP;
- completion of NC-0, because the exact MARCS-IP site/capacity decisions and
  lawful IQ fixtures remain open.

Verification:

```text
python -m pytest
python -m ruff check .
python -m mypy
python -m build
```
