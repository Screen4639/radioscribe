# RadioScribe support matrix

This matrix defines the Phase 1 test baseline for RadioScribe 2.8.x. Items not
listed here may work but are not release-gated.

| Component | Supported/tested baseline |
| --- | --- |
| Python | CPython 3.10 through 3.13 |
| Windows | Windows 11; CI also validates the current GitHub-hosted Windows image |
| Linux | Ubuntu 24.04 LTS; CI also validates the current GitHub-hosted Ubuntu image |
| SDRTrunk | Existing per-call MP3 filename integration; validate against the operator's installed release before shipping |
| Whisper | faster-whisper 1.2.1; CPU `int8` with `small.en` is the reference configuration |
| Browsers | Current stable Chrome, Edge, and Firefox; Safari is best-effort |

RadioScribe is not currently certified for public-internet, life-safety, CJIS,
or evidentiary deployments. SDRTrunk, radio hardware, and decoding performance
remain environment-specific and require an operator acceptance run.
