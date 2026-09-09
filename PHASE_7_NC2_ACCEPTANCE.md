# Phase 7 NC-2 acceptance

Status: hardware-independent foundation implemented; hardware acceptance open  
Date: 2026-08-28

Implemented without changing the live configuration or accessing radio hardware:

- capability-based device descriptors and deterministic stable selection from
  driver plus hardware serial;
- frequency, sample-rate, and PPM configuration validation;
- cumulative received/dropped-sample and reconnect counters;
- bounded reconnect attempts with actionable terminal errors;
- frequency-error measurement against a reference carrier;
- duration- and byte-bounded atomic IQ fixture publication with SHA-256 JSON
  manifests;
- SHA-256 verification for packaged capture-service artifacts;
- bounded diagnostics archives with recursive identifier redaction;
- protocol-v2 simulator support for probe, configure, status,
  reload-channels, and IQ-fixture commands;
- automated tests for lifecycle, validation, bounds, cleanup, checksums,
  redaction, calibration, and subprocess protocol integration.

Not implemented or claimed:

- a production SoapySDR backend or packaged native Windows service;
- successful probing of the Nooelec NESDR SMArt v5;
- a dashboard setup wizard;
- calibration from live samples, rather than a supplied measured/reference
  frequency pair;
- the eight-hour hardware soak, repeated cold starts, disconnect/device-in-use
  hardware tests, or IQ replay tolerance acceptance required by NC-2.

NC-2 therefore remains open until the production backend, UI, packaging, and
hardware acceptance items pass. The new boundary is ready for that work
without hard-coding the first tuner model.
