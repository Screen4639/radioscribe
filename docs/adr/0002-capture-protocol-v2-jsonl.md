# ADR 0002: JSON-lines is the NC-1 reference transport

Status: provisional for simulator only  
Date: 2026-08-28

## Decision

Use UTF-8 JSON-lines for the deterministic NC-1 simulator and conformance
fixtures. The message schema is transport-neutral. This does not select the
production Windows IPC transport.

## Consequences

Fixtures remain human-readable and dependency-free. Audio is base64 encoded
only in bounded test messages; production IQ and sustained audio transport
requires profiling and a later ADR.

