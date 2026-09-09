# ADR 0001: Native capture runs outside Flask and the transcription worker

Status: accepted  
Date: 2026-08-28

## Decision

Native sample acquisition and real-time DSP run in a separately supervised
service. Flask remains the operator control plane and the Python transcription
worker consumes completed call audio and metadata. Raw IQ never passes through
Flask.

## Consequences

A decoder or driver crash can be contained without taking down history or
transcription. The service requires a versioned local protocol, supervision,
diagnostics, and packaging. The service implementation language and IPC
transport remain open pending NC-0/NC-1 comparisons.

