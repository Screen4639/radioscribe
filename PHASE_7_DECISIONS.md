# Phase 7 decisions

Status: open  
Created: 2026-08-28

This is the controlled record for decisions that gate native capture. An open
item is not permission to infer a value from the current SDRTrunk installation.

| Decision | Status | Current answer | Evidence needed |
|---|---|---|---|
| First SDR device and hardware revision | decided, probe pending | Nooelec NESDR SMArt v5 | SoapyRTLSDR probe output and Windows driver verification |
| Hardware breadth | decided | Use a capability-based SoapySDR boundary; Nooelec v5 is the first validated device, not a hard-coded device | Each additional device/driver receives its own support profile |
| System-data providers | decided | Manual entry plus versioned CSV and JSON/YAML import/export are always available; authenticated RadioReference import is optional | CSV/canonical schemas and fixtures; RadioReference key, terms review, and fixture response for that provider only |
| First live radio system/site | partially decided | Ohio MARCS-IP; exact site is still unknown | Owner county/site, control frequencies, lawful fixture |
| First conventional mode | recommendation pending | NFM first, followed immediately by P25 Phase 1 | Owner approval and representative recording |
| Required simultaneous call capacity | open | Unknown | Busy-hour observation and tuner bandwidth |
| Decoder distribution | recommendation pending | Bundled MIT/permissive analog core plus one-click, separately reviewed decoder packs | Owner approval, dependency audit, and legal review |
| Native service runtime | spike required | C++ is the leading candidate | NC-0 build/packaging comparison ADR |
| Local IPC transport | spike required | No selection | NC-1 transport comparison ADR |
| Default source migration | decided | Existing installs remain on their configured file source | Phase 7 plan rollback rule |

Changes require a dated ADR or an added row; do not silently rewrite a prior
decision.
