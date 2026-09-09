# Phase 7 — Native capture and protocol ecosystem

Status: Phase 7 implementation plan for owner and Claude review  
Prepared: 2026-08-28  
Revised: 2026-08-28 — feature-integration research pass (Claude); see Appendix C  
Scope: native conventional and trunked radio reception while retaining SDRTrunk
as a supported fallback

## Phase 7 goal

Deliver first-class native conventional and trunked radio capture without
removing SDRTrunk compatibility, using a modular hardware/DSP/decoder
architecture that can expand across radio systems and operating platforms.

Phase 7 is divided into milestones NC-0 through NC-7 below. Those milestone
labels remain stable so design, implementation, and acceptance work can be
reviewed and released in manageable increments.

### Entry gate

Phase 7 research and fixture collection may proceed now. Production code that
claims native hardware or protocol support starts only when:

- the existing professionalization backlog and Phase 6 acceptance checks pass;
- the first hardware/protocol pair and repeatable reference setup are named;
- monitoring that reference system is lawful for the operator;
- source licenses, redistribution duties, and codec/patent questions have
  separate written dispositions; and
- SDRTrunk fallback and rollback have automated regression coverage.

This prevents a broad ecosystem goal from becoming several simultaneous,
unverifiable decoder projects.

## 1. Decision summary

RadioScribe should add a **headless native capture service** rather than put
real-time DSP inside Flask or the transcription worker. The service owns SDR
devices, channelizes IQ samples, demodulates/decodes signals, follows trunked
calls when applicable, and emits versioned call/audio/health events to the
existing RadioScribe pipeline.

The recommended stack is:

- Keep the RadioScribe application and native capture protocol MIT licensed.
- Use SoapySDR as the primary vendor-neutral hardware abstraction. Its Boost
  1.0 license is permissive and it supports independently installed device
  modules ([SoapySDR](https://github.com/pothosware/SoapySDR)).
- Evaluate a small permissive DSP layer, with liquid-dsp without FFTW as the
  leading candidate. Its documentation warns that linking FFTW changes
  distribution obligations
  ([liquid-dsp](https://github.com/jgaeddert/liquid-dsp)). NC-0 must compare it
  with GNU Radio 4 and a minimal implementation before an architecture
  decision record (ADR) freezes the runtime.
- Implement analog conventional reception directly first: AM, narrowband FM,
  wideband FM, squelch, CTCSS, and DCS. It is the smallest useful vertical
  slice and proves that native capture is not limited to trunked systems.
- Put each digital voice or trunk-control family behind a decoder adapter.
  Reuse or port permissively licensed decoder code only after a file-by-file
  dependency and provenance audit. Run GPL engines as optional, separately
  installed processes rather than linking them into the MIT service.
- Preserve the existing SDRTrunk file plugin indefinitely. Users choose a
  source; native capture is not a forced migration.

This does **not currently justify changing RadioScribe from MIT**. Copyleft
obligations depend on the actual code, linking, communication, packaging, and
distribution arrangement; a process boundary is useful architecture but not an
automatic legal safe harbor. Record counsel's disposition before a public
bundle. This document is engineering guidance, not legal advice.

## 2. What “native” means

Native mode must start, configure, monitor, and recover radio reception from
RadioScribe without requiring the SDRTrunk UI. It may use separately packaged
libraries and decoder workers, but the normal operator workflow belongs to
RadioScribe.

Native mode includes both:

1. **Conventional channels:** fixed-frequency AM, NFM, WFM, and supported
   digital voice channels. There is no control channel to follow.
2. **Trunked systems:** a continuously decoded control channel creates and
   tears down traffic-channel receivers, subject to SDR bandwidth, tuner count,
   priorities, and allow/deny rules.

Encrypted calls must be identified and skipped or recorded as metadata. The
project will not attempt to defeat encryption. Known-key decryption is outside
the initial scope even where another project supports it.

Native does not mean every decoder must be newly written. It means RadioScribe
owns installation, configuration, health, the call model, and the operator
workflow. A contained decoder worker can meet that goal when its license and
distribution model are approved.

### Non-goals for the first native release

- transmitting or controlling transmit-capable radios;
- unknown-key decryption or bypassing access controls;
- claiming every SoapySDR-visible device as supported;
- raw-IQ transport through Flask or unlimited IQ retention;
- multi-site operation, remote capture nodes, or mobile capture;
- replacing SDRTrunk before parity is measured and rollback is proven.

## 3. Why this architecture

Established projects converge on reusable device, DSP, decoder, and control
boundaries:

- SDRTrunk is a cross-platform GPL-3.0 application with P25, DMR, LTR,
  Passport, MPT-1327, analog and auxiliary signalling support; it remains the
  best compatibility reference and fallback
  ([project](https://github.com/DSheirer/sdrtrunk),
  [protocol overview](https://github.com/DSheirer/sdrtrunk/wiki/)).
- OP25 demonstrates separate configurations and receiver paths for P25
  conventional, P25 Phase 1/2 trunking, NBFM, and experimental DMR/Motorola
  modes ([OP25 capabilities](https://github.com/boatbod/op25/blob/master/README.md)).
- DSD-FME covers a broad set of digital conventional and trunked families,
  including P25, DMR, NXDN, EDACS/ProVoice, YSF, dPMR, M17, and X2-TDMA. Its
  documented conventional scanner also shows why scanning many intermittent
  frequencies with one tuner is less reliable than simultaneous bandwidth or
  multiple tuners
  ([DSD-FME](https://github.com/lwvmobile/dsd-fme/blob/audio_work/README.md),
  [usage](https://github.com/lwvmobile/dsd-fme/blob/audio_work/examples/Example_Usage.md)).
- Trunk Recorder is the closest integration comparison for the first P25
  milestones: it uses GNU Radio and OP25 for P25/SmartNet trunked systems and
  conventional P25, DMR, and analog calls. It is GPL-3.0 and does not list
  Windows as a supported platform, so NC-0 must compare an external adapter
  with a native decoder module before choosing bespoke P25 work
  ([Trunk Recorder](https://github.com/TrunkRecorder/trunk-recorder)).
- SDRangel uses device and demodulator plugins plus a headless server and REST
  API, validating the service/plugin model, but it is GPL-3.0 and should be an
  optional adapter rather than linked into an MIT core
  ([SDRangel](https://github.com/f4exb/sdrangel),
  [server architecture](https://github.com/f4exb/sdrangel/blob/master/sdrsrv/readme.md)).
- GNU Radio 3 is mature but GPL-3.0 and operationally heavy for the default
  Windows install. GNU Radio 4 has a promising MIT core and plugin model, but
  it is a major modernization effort and its downstream blocks can use other
  licenses. Compare it in the NC-0 spike and reassess at the NC-3 exit review
  (matching §6) instead of making an evolving runtime a launch dependency
  ([GNU Radio 3](https://github.com/gnuradio/gnuradio),
  [GNU Radio 4 core](https://github.com/gnuradio/gnuradio4-core)).

The practical conclusion is to own the orchestration, event contract, analog
path, recording, and operator experience while integrating mature protocol
decoders through replaceable boundaries.

## 4. Proposed component boundaries

### 4.1 `radioscribe-capture` service

A separate supervised process for deterministic streaming and direct SDR/DSP
access. C++ is the leading Windows-first candidate, but NC-0 must compare build
reproducibility, driver loading, crash isolation, packaging, and maintainability
before an ADR chooses C++, Rust, GNU Radio 4, or an adapted engine. Python
remains the control-plane client and test harness, not the per-sample DSP loop.

Responsibilities:

- enumerate devices and expose stable device identifiers;
- claim/release tuners and report conflicts;
- set frequency, sample rate, gain, PPM correction, bias tee, and antenna;
- distribute one wide IQ stream to multiple in-band channel receivers;
- support multiple physical tuners;
- apply frequency translation, filtering, resampling, demodulation, squelch,
  symbol recovery, and decoder routing;
- maintain call lifecycle and write WAV/FLAC atomically;
- emit structured events, metrics, and actionable errors;
- contain a crashing decoder without taking down RadioScribe.

### 4.2 Versioned control/event protocol

Evolve the in-process-only iterator in `captureapi.py` into a transport-neutral
schema without breaking API v1 file plugins. NC-1 compares a local WebSocket,
named pipe/Unix socket, and length-delimited JSON over loopback, then records
the choice in an ADR. Reserve binary frames or shared memory for IQ/audio only
if profiling proves they are needed. Do not send raw IQ through Flask.

Required commands include `probe`, `configure`, `start`, `stop`, `status`,
`reload_channels`, and `record_iq_fixture`. Required events include source
ready/stopped/error, signal acquired/lost, control-channel state, call grant,
call start/audio/end, decoder metrics, dropped samples, and tuner saturation.
Every message carries protocol version, source/channel/call identifiers,
monotonic sequence, UTC timestamp, and optional protocol-specific metadata.

Commands are idempotent and carry request IDs. Events define replay and
duplicate semantics, service restart creates a new instance ID, heartbeats have
a deadline, and negotiation fails closed with an actionable error. The local
endpoint uses OS access controls and authentication if it becomes remotely
reachable.

The existing `CaptureEvent` is a useful seed but lacks sequence numbers,
frequency, modulation/protocol identity, timeslot, signal/error metrics,
encryption state, end reason, and schema version.

Call events additionally carry **per-transmission source attribution**: an
ordered list of source-unit segments, each with unit/radio identifier, start
offset within the call audio, duration, and emergency flag, plus a per-
frequency segment list with decode error counts. Trunk Recorder's per-call
JSON (`srcList`/`freqList`) is the field-proven precedent. This is what lets
RadioScribe align transcript segments with the radio that spoke them and, via
the existing personnel-linking feature, attribute transcribed speech to a
person — a capability no comparable system offers today because none of them
transcribe. The schema treats attribution as optional per protocol; analog
channels without signalling simply omit it.

The event schema must also be sufficient — without a v3 protocol bump — for
the outbound integrations the wider ecosystem has standardized on (OpenMHz,
Broadcastify Calls, and Rdio Scanner uploaders; MQTT status; a Prometheus-
format metrics endpoint reusing Phase 3 observability). Shipping those
adapters stays out of scope until after NC-5, but NC-1 verifies the schema
carries every field their upload APIs require so they remain plug-in work,
not protocol redesign.

### 4.3 Receiver and decoder modules

Use explicit capability descriptors rather than detecting features by module
name. A module declares:

- protocol and conventional/trunked modes;
- accepted sample type/rates and occupied bandwidth;
- voice codec requirement;
- metadata fields and encryption detection;
- platforms and architectures;
- module/license/version and redistribution status;
- fixture-pack version and conformance result.

A module must be testable from captured IQ/symbol fixtures without radio
hardware. Unknown metadata must stay unknown; it must never be guessed.

Decoder workers are treated as untrusted availability dependencies: bound CPU,
memory, output size, restart rate, and queues; validate every event; and
quarantine repeated crashes without stopping file ingest, transcription, or
the dashboard.

### 4.4 Scheduler

The scheduler plans receivers against tuner bandwidth. It must distinguish
simultaneous monitoring from scan-and-wait behavior and display when calls can
be missed. Trunk control has a reserved receiver. Traffic receivers are
allocated by monitoring-group priority, with visible capacity limits and
dropped-call reasons. Conventional priority must use the same policy rather
than a second unrelated scheduler.

Before starting, the planner produces a human-readable capacity result:
receivers required, spectrum covered per tuner, channels requiring scanning,
unsupported combinations, and the exact overload policy. Impossible plans do
not partially start.

### 4.5 Onboarding and discovery

Configuration must support both assisted import and complete manual setup. All
sources feed one canonical, versioned system/channel model and the same schema
validation; downstream capture code must not care where a configuration came
from.

- **RadioReference import.** Where the operator has a RadioReference account,
  import a selected system's control channels, site frequencies, and known
  talkgroups through the approved authenticated API. RadioReference is an
  optional provider, never required to configure or operate RadioScribe.
- **CSV import/export.** Accept a documented UTF-8 CSV template for systems,
  sites/frequencies, conventional channels, and talkgroups. Provide a sample
  file and export the same schema so operators can round-trip, bulk-edit, and
  move configurations without a third-party account. Report row and column for
  every error.
- **JSON/YAML import/export.** Accept RadioScribe's versioned canonical schema
  for backups, automation, and richer fields that do not fit cleanly in CSV.
  Reject unknown schema versions with migration guidance.
- **Manual setup.** The dashboard supports creating and editing a conventional
  channel or trunked system/site/talkgroup without any import. Required fields,
  frequency units, protocol variants, and tuner-capacity consequences are
  validated and explained before saving.
- **Safe preview and merge.** Every importer parses into a preview showing
  additions, changes, conflicts, duplicates, and invalid rows. The operator
  selects replace, merge, or cancel; replace requires explicit confirmation.
  Imports are atomic, create a recoverable configuration backup, record an
  audit event with source and counts, and never silently overwrite existing
  configuration or store third-party credentials in an export.
- **Talkgroup discovery.** Talkgroups observed on the control channel but
  absent from configuration are surfaced in the dashboard as unlabeled
  discoveries with first/last-heard times and call counts, ready for one-click
  labeling and monitoring-group assignment. Unknown stays unknown until the
  operator names it.
- **Automatic frequency calibration.** Consumer tuners ship with several PPM
  of frequency error — enough at 700/800 MHz to miss a channel entirely.
  The service supports automatic PPM correction measured against a locked
  control channel or reference carrier (SDRTrunk enables this by default),
  with the measured offset shown in diagnostics rather than hidden.

## 5. Intended support matrix

Support labels are `experimental`, `validated`, and `supported`. A protocol is
never advertised from decoder documentation alone; it advances only with
RadioScribe fixtures, hardware tests, recovery tests, and published limits.

| Order | Mode/family | Delivery method | Reason |
|---|---|---|---|
| 1 | Conventional AM/NFM/WFM | native permissive core | Broad usefulness; validates devices, DSP, squelch and recording |
| 2 | CTCSS/DCS and MDC-1200 metadata | native module | Common analog public-safety/business-radio workflow |
| 3 | P25 Phase 1 conventional | audited decoder worker/module | Establishes digital framing and IMBE audio path |
| 4 | P25 Phase 1 trunking, then Phase 2 | selected engine behind control + traffic adapters | Provides parity for the owner's current MARCS-IP workflow without presupposing a rewrite |
| 5 | DMR conventional, Tier II, then Tier III/Capacity Plus/Connect Plus | decoder modules | Large conventional and commercial trunked user base |
| 6 | NXDN conventional, Type-C/Type-D trunking | decoder modules | Important non-P25 conventional/trunked coverage |
| 7 | LTR/Passport/MPT-1327, EDACS, and SmartNet/SmartZone | control modules, analog voice first | Legacy systems; compare SDRTrunk/DSD-FME/Trunk Recorder behavior (Trunk Recorder still ships SmartNet support) |
| 8 | D-STAR, YSF, M17, dPMR | optional decoder modules | Amateur/business coverage after core public-safety paths stabilize |
| Later | TETRA, paging/data modes, satellites | separate proposals | Different complexity, legal/regional, UI and data models |

The first validation target is the owner's **Nooelec NESDR SMArt v5**. The
device boundary must remain capability-based through SoapySDR rather than
checking for that product name. After the first target, candidate profiles are
RTL-SDR Blog V3/V4, Airspy Mini/R2, SDRplay RSP, HackRF, and PlutoSDR, ordered
by available hardware and fixtures. SoapySDR support is not itself a support claim:
each device/module/driver combination needs a tested gain, sample-rate,
disconnect, and restart profile.

**Simulcast (LSM/CQPSK) is a launch requirement for row 4, not a diagnostic
afterthought.** Ohio MARCS-IP — the owner's stated target — operates many
simulcast sites (per RadioReference: Cuyahoga, Columbus, and Geauga simulcast
sites among others), and LSM/CQPSK cannot be decoded cleanly through an
FM-discriminator demodulation path; it needs a true CQPSK/QPSK demodulator
with simulcast-aware symbol timing. This is the single most common failure
mode reported by hobby-built P25 receivers. The NC-0 P25 spike therefore must
demonstrate decode on a fixture captured from the owner's actual simulcast
site, and any engine that only offers discriminator-style C4FM demodulation
fails the spike for this system. Conversely, MARCS-IP is Phase 2 *capable*
but not Phase 2 *enabled* per RadioReference, which lowers the urgency of
Phase 2 TDMA (and its separate AMBE-family clearance) relative to getting
Phase 1 simulcast right.

Codec/patent status is intentionally not summarized as an expiry date in this
matrix. P25 Phase 1 and the AMBE-family modes used by P25 Phase 2, DMR, NXDN,
and D-STAR require separate, jurisdiction-aware clearance at NC-0. Repository
licenses do not necessarily grant patent rights. SDRTrunk's current practice
of leaving JMBE out of its application bundle and letting users build/select it
separately is a distribution precedent to evaluate, not a legal conclusion
([JMBE guidance](https://github.com/DSheirer/sdrtrunk/wiki/JMBE),
[preferences](https://github.com/DSheirer/sdrtrunk/wiki/User-Preferences)).

## 6. Licensing and distribution gates

Create `THIRD_PARTY_CAPTURE.yml` before importing decoder code. Record for
every dependency: exact release/commit and hashes, license/SPDX identifier,
copyright, source URL, linking/process relationship, modifications,
source-offer/notice requirements, approved distribution targets, and reviewer.
Maintain a separate `PROTOCOL_CLEARANCE.md` for codec patents, trademarks,
standards access, radio/recording law, encryption policy, jurisdictions,
decision owner, evidence, and review date.

Current candidate assessment:

| Component | Reported license | Recommended relationship |
|---|---|---|
| RadioScribe | MIT | retain |
| SoapySDR | Boost-1.0 | link/use as hardware abstraction |
| liquid-dsp | MIT | link without FFTW in permissive builds |
| DSD-FME | differing notices across source/dependencies | audit every reused file and dependency; begin as optional process adapter |
| mbelib | ISC headers | audit full repository and current codec/patent position before distribution |
| SDRTrunk | GPL-3.0 | existing external application/file adapter |
| SDRangel | GPL-3.0 | optional external REST/process adapter only |
| GNU Radio 3 / OP25 / Trunk Recorder | GPL family | NC-0 external-engine spike; no linking into an MIT distribution without an approved license model |
| GNU Radio 4 core | MIT | compare in NC-0 and reassess at NC-3; audit every required downstream block |

Do not change RadioScribe’s license merely to maximize inbound compatibility.
GPL-3.0 would allow direct combination with GPL-3.0 code and encourage
copyleft contributions, but it would also change downstream obligations for
the entire application and still would not solve proprietary driver or voice
codec rights. Make that change only after a written dependency graph proves
that a combined GPL implementation is the best maintainable product, owner
approval, contributor permission/relicensing analysis, and legal review.

Offer two distribution profiles if necessary:

- **Core:** MIT RadioScribe plus permissive native analog/device service.
- **Community decoder pack:** separately installed open-source decoder workers
  with their own licenses, notices, sources, and update channel.

## 7. Delivery plan

Each milestone is independently releasable and keeps SDRTrunk functional.

### NC-0 — requirements, samples, and legal inventory

- Identify the owner’s tuner model/revision, antenna path, target frequencies,
  P25 site/control channels, and expected concurrent traffic.
- Capture sanitized IQ fixtures for quiet, weak, busy, simulcast, conventional,
  control-channel loss, and device-disconnect cases. The simulcast fixture must
  come from the owner's actual MARCS-IP simulcast site, because LSM/CQPSK
  decode capability is a pass/fail criterion for the P25 spike (§5).
- Establish lawful recording/monitoring guidance by jurisdiction and publish
  an encrypted-call policy.
- Complete the third-party ledger and choose the voice-decoder distribution
  approach.
- Time-box comparison spikes for (a) SoapySDR plus minimal DSP, (b) GNU Radio
  4, and (c) Trunk Recorder or another existing decoder-worker integration.
- Write ADRs for service runtime, IPC, audio container, dependency/distribution
  model, and the first hardware/protocol pair.
- Set numeric thresholds from reference data for sample loss, missed/duplicate/
  truncated calls, metadata error, boundary timing, resource use, and recovery.

Exit: hardware/protocol matrix, per-protocol clearance, redistribution
decision, ADRs, numeric thresholds, and repeatable fixtures are approved. The
spikes produce a build/buy/adapt decision for P25; “write our own” is not the
default. No implementation milestone may bypass this gate.

### NC-1 — protocol v2 and simulator

- Extend `captureapi.py` into versioned commands/events and add schema
  compatibility rules.
- Build a fake capture service that replays deterministic call, audio, overload,
  disconnect, and malformed-event fixtures.
- Make RadioScribe consume service events while retaining file plugins.
- Add backpressure, restart, duplicate-event, and clean-shutdown tests.
- Add API v1/v2 compatibility, unsupported-version, heartbeat-timeout,
  malicious/oversized-event, partial-audio, and worker-quarantine tests.
- Add a feature flag and one-action rollback to file ingest.

Exit: the complete native event pipeline passes offline without hardware or
SDRTrunk; SDRTrunk conformance and file behavior remain unchanged; rollback
loses no accepted call or audit record.

### NC-2 — device service and IQ recorder

- Package the Windows capture service with SoapySDR and one selected tuner.
- Implement probing, stable device selection, configuration, sample-loss
  counters, reconnect, and bounded IQ recording.
- Implement automatic PPM/frequency-error calibration against a locked
  reference (§4.5), with the measured offset visible in diagnostics.
- Add a dashboard setup wizard and diagnostics export.
- Sign or checksum shipped service artifacts and verify them before launch.
- Bound diagnostic capture by duration and disk size and redact configured
  identifiers from exported diagnostics.

Exit: an 8-hour soak plus repeated cold starts have zero unexplained service
exits; disconnect/reconnect and device-in-use failures recover or explain
themselves; fixtures replay within declared tolerances.

### NC-3 — native conventional analog

- Add AM/NFM/WFM, squelch, hang time, per-channel gain, CTCSS/DCS, simultaneous
  in-band receivers, scanning for out-of-band channels, and call segmentation.
- Keep a short pre-roll ring buffer per receiver so the audio written for a
  call begins *before* the squelch-open decision — squelch detection latency
  otherwise clips the first syllable of every transmission, which is exactly
  the syllable transcription needs most (unit callsigns lead transmissions).
- Add an optional audio-conditioning chain before transcription (DC block,
  speech-band high-pass, AGC/loudness normalization). Enable it by default
  only if A/B runs on NC-0 fixtures show measured transcription-accuracy
  improvement; “sounds better” is not evidence.
- Reuse monitoring groups for record/transcribe/priority controls.
- Show signal, squelch, scan-versus-simultaneous mode, and missed-call risk.

Exit: at least 24 hours of comparison against a reference receiver with
measured false starts, missed calls, audio quality, boundaries, scanning loss,
and recovery meeting NC-0 thresholds. The UI never describes sequential
scanning as simultaneous monitoring.

### NC-4 — first digital conventional path

- Implement the NC-0 P25 build/buy/adapt decision behind the stable decoder
  boundary, then deliver P25 Phase 1 conventional from fixture through decoded
  audio and metadata.
- Validate weak-signal and encrypted-call behavior.
- Freeze the decoder-module ABI only after this second implementation exercises
  it.

Exit: published corpus results and no regression in analog or SDRTrunk mode.

### NC-5 — P25 trunking parity

- Add Phase 1 control/channel grants, Phase 1 and Phase 2 traffic, talkgroup and
  radio identifiers, patches, priorities, multi-tuner/wideband scheduling,
  control-channel rotation, and simulcast diagnostics.
- Emit per-transmission source attribution (§4.2) and wire it through to
  transcript display: each transcript segment shows the source radio and, via
  the existing personnel links, the person, wherever the protocol provides it.
- Suppress duplicate ingestion for patched/supergroup calls — one voice event
  granted to a patch must produce one recording and one transcript, with the
  patch membership recorded in metadata, not N copies.
- Import site/talkgroup data from RadioReference and surface control-channel
  talkgroup discoveries per §4.5. The same configuration must also be
  achievable through CSV, JSON/YAML, or manual entry; RadioReference access
  does not gate NC-5.
- Run native and SDRTrunk side by side from a splitter or recorded IQ without
  allowing both programs to claim one tuner.
- Validate Phase 1 before enabling Phase 2 distribution; Phase 2 cannot ship
  until its separate codec clearance is approved. Note that the owner's
  MARCS-IP target runs Phase 1 today (§5), so Phase 2 does not gate parity.

Exit: a multi-day parity report covers grant capture rate, missed/late calls,
decode/audio quality, call boundaries, metadata accuracy, CPU/RAM, overload,
and recovery. Native becomes the recommended default only after meeting agreed
thresholds.

### NC-6 — DMR and NXDN

- Add one conventional mode before each trunked mode.
- Reuse the same service, scheduler, event, fixture, and UI contracts.
- Publish exactly which tiers/system variants/timeslots are supported.

Exit: independent fixture and live-system validation for every advertised
variant.

### NC-7 — ecosystem expansion and additional platforms

- Add legacy trunking and optional amateur/business decoder packs in the matrix
  order above, based on actual demand and available lawful fixtures.
- Port the already validated service to Linux, then macOS; do not equate a
  successful compile with device support.
- Add remote SoapySDR or capture-node support only after authentication,
  encryption, clock synchronization, and packet-loss behavior are specified.

Exit: platform/device/protocol combinations have separate support claims and
install/update/rollback tests.

### Release and rollback rule for every milestone

- Native remains opt-in through NC-4. It becomes the default only for an exact
  supported device/protocol combination after NC-5 parity passes.
- Configuration migrations are additive and reversible; downgrade tests use a
  copy of the last released configuration and database.
- The supervisor uses bounded exponential backoff and a crash-loop circuit
  breaker. It never launches SDRTrunk and native capture against one tuner.
- Fallback occurs only under an operator-approved policy, emits an audit event,
  and cannot create duplicate ingestion.
- Every release publishes its support matrix, dependency/clearance record,
  limitations, diagnostics procedure, and rollback instructions.

## 8. Required measurements

Every native release records:

- RF sample drops and tuner overruns;
- control-channel uptime and grant count;
- calls expected, captured, late, truncated, duplicated, and missed;
- call-start/end timing error against reference;
- metadata mismatches by field;
- audio duration, clipping, silence, and decode error metrics where available;
- CPU, memory, disk throughput, queue delay, and thermal throttling;
- recovery time after tuner removal, decoder crash, service restart, control
  channel loss, and database/web restart.

Targets must be set from NC-0 fixtures and reference runs. “Seems to work” is
not an acceptance criterion.

Comparisons use synchronized inputs where possible. Over-the-air runs with two
receivers document splitter loss, antenna differences, clock error, and time
alignment so RadioScribe is not credited or blamed for a different RF input.

## 9. Configuration migration

Replace the single overloaded `capture` block incrementally with named sources:

```yaml
capture:
  active_source: local_native
  sources:
    local_native:
      kind: native_service
      endpoint: "local"
      device: "discover"
    sdrtrunk_fallback:
      kind: file_ingest
      plugin: sdrtrunk
      recordings_dir: "C:/SDRTrunk/recordings"
```

The migration must preserve the existing block and behavior until the user
explicitly chooses native mode. Never auto-switch a working installation.

Source and channel configuration remain separate: devices describe available
RF bandwidth, while channels describe frequency, mode, system, decoder,
recording, transcription, and priority. Secrets never appear in diagnostics.

## 10. Questions for the owner before NC-0 exits

1. What exact SDR tuner model and hardware revision are in use now?
2. Is the primary target still Ohio MARCS-IP, and which site/control
   frequencies are required?
3. Which conventional services matter first: analog NFM, P25, DMR, NXDN,
   aviation AM, or something else?
4. How many simultaneous calls must be captured, and is purchasing a second
   tuner acceptable when bandwidth requires it?
5. Should public releases include optional decoder binaries, or should users
   install decoder packs separately?

Answers are captured in a dated `PHASE_7_DECISIONS.md`; changing them requires
an ADR update rather than silently changing defaults.

## 11. Claude review brief

Claude should challenge this plan before implementation and return concrete
edits, not a parallel roadmap. Review these points:

- Is a C++ SoapySDR/liquid-dsp service the lowest-risk Windows-first choice,
  or can another runtime demonstrate equal driver and packaging support?
- Does the process boundary keep GPL components sufficiently separate for the
  intended distribution model? Identify every conclusion that requires counsel.
- Audit DSD-FME/mbelib code and dependency licenses rather than relying only on
  repository-level labels.
- Are the service protocol fields enough for conventional, TDMA, trunked,
  patched, encrypted, GPS, and data-only events without protocol-specific
  leakage into RadioScribe core?
- Can the current transcription/file pipeline consume streaming call events
  without losing its restart, audit, retention, and monitoring-group behavior?
- Are NC-3 and NC-5 acceptance metrics measurable from available equipment and
  fixtures, and what numeric thresholds should be adopted?
- Identify any unsupported claims in the intended matrix and cut them rather
  than guessing.
- Produce a PR-sized NC-0/NC-1 task list with likely files, tests, risks, and
  rollback points. Do not implement native DSP until the owner questions and
  licensing gate are resolved.

## Appendix A — prior Claude review notes (superseded)

The actionable parts of this review are integrated into Sections 1–7. The
notes below are retained only as review provenance. They are not approved
license or patent determinations; where they conflict with NC-0's clearance
records and ADRs, those controlled records govern.

### Original review findings (2026-08-28)

Reviewed against the current `captureapi.py` seed and web-verified against
current sources (not repository-level claims alone). No change to
RadioScribe's MIT license is warranted by this review.

1. **Missing prior art: `trunk-recorder`.** GPL-3.0, actively maintained
   (TrunkRecorder/trunk-recorder, last updated 2026-07-23), uses GNU Radio +
   OP25 libraries to follow a P25/SmartNet control channel and spin up
   per-talkgroup traffic recorders — the closest existing project to Phase
   7's own goal. Add it to §3's prior-art list, and evaluate running it as an
   external process/adapter (same trust boundary as SDRTrunk today) for P25
   trunking before committing to bespoke decoder modules at NC-4/NC-5. It may
   shorten that milestone materially.

2. **Codec patent status is a distinct axis from source-code license and
   belongs in §5/§6 explicitly.** IMBE (P25 Phase 1's voice codec) is
   patent-expired worldwide (expired around 2012). AMBE+2 (P25 Phase 2, DMR,
   NXDN, D-STAR) already expired in Europe/Canada (~2024) but was extended in
   the US to ~2028 via patent term adjustment. This means the §5 ordering
   (P25 Phase 1 before DMR/NXDN/P25P2) has a sharper justification than
   "framing established first": P25 Phase 1 is the only near-term protocol
   whose core codec is fully patent-clear everywhere, while DMR/NXDN/P25P2
   carry live US patent exposure independent of any source license. Add a
   patent-status column (or footnote) to the §5 table and flag AMBE+2 items
   for explicit legal review before any US-facing distribution, not just
   copyright/SPDX review.

3. **Precedent for the "Community decoder pack" model already exists and
   should be cited.** SDRTrunk itself does not bundle its AMBE/IMBE decoder
   (`jmbe`) for exactly this patent reason — it ships a separate "JMBE
   Creator" that the end user runs locally to build/obtain the codec
   themselves, keeping patent liability off the GPL-3.0 main application.
   §6's two-profile proposal (Core vs. Community decoder pack) is
   independently validated by this multi-year field precedent; cite it
   directly rather than presenting the split as a novel proposal.

4. **GNU Radio 4 is moving faster than "reassess after first release"
   assumes.** Its MIT-licensed core got an official community-stewardship
   announcement in 2026-05, with active development through late 2025/2026.
   This doesn't change the NC-0/NC-1 plan, but the GR4 reassessment
   checkpoint should move up to the NC-3 exit review rather than being
   deferred indefinitely — the calculus (mature MIT DSP core, potential
   compatibility with the GPL GNU Radio/OP25/trunk-recorder ecosystem for
   process-isolated adapters) may already be favorable by then.

5. **Confirmed accurate, no change needed:** SoapySDR is Boost-1.0;
   liquid-dsp is MIT and only pulls in GPL-2.0 obligations if built against
   FFTW (ship without it, as the plan already says); DSD-FME is genuinely
   mixed ISC/GPLv2 per-file, so the "audit before reuse" gate in §6 stays as
   written.

Sources: [trunk-recorder](https://github.com/TrunkRecorder/trunk-recorder),
[SDRTrunk JMBE wiki](https://github.com/DSheirer/sdrtrunk/wiki/JMBE),
[jmbe patent notice](https://github.com/DSheirer/jmbe),
[GNU Radio 4 community stewardship](https://www.gnuradio.org/news/2026-05-21-gr4-community-stewardship/),
[SoapySDR](https://github.com/pothosware/SoapySDR),
[liquid-dsp FFTW note](https://github.com/cjcliffe/liquid-dsp),
[DSD-FME license](https://github.com/lwvmobile/dsd-fme/blob/audio_work/README.md).

## Appendix B — completed Codex review brief

This brief is retained as provenance for the 2026-08-28 plan review. Its work
has been incorporated above and it is not an outstanding implementation gate.
References to "§12" below mean the review findings now retained as Appendix A;
the section was renumbered when this document was restructured.

Codex should independently verify §12 before anyone treats it as settled —
Claude's own citations, not just the plan's original claims. Do not
implement any Phase 7 code in this pass; this is a research/verification
pass only, same rule as §11.

Start by reading, in order: this file in full (including §12 above),
`captureapi.py` (the Phase 6 boundary §12 was checked against),
`PROFESSIONALIZATION_PLAN.md`'s Phase 7 sections, `CLAUDE_HANDOFF.md` for
current gating state, and `git status --short` (the tree may still be
dirty).

Verify each §12 claim independently rather than trusting Claude's
characterization of its sources:

1. `trunk-recorder` is GPL-3.0, actively maintained, and uses GNU Radio +
   OP25 libraries for P25/SmartNet control-channel following and
   traffic-channel recording. Sanity-check whether adapting to it as an
   external process is actually less engineering effort than the plan's
   original bespoke-decoder-module path for NC-4/NC-5, or whether its own
   process model/config/output format costs about the same to integrate.
2. IMBE (P25 Phase 1) patents have expired worldwide (~2012); AMBE+2 (P25
   Phase 2, DMR, NXDN, D-STAR) remains under active US patent protection
   until ~2028 (expired in EU/Canada ~2024). Verify these dates from
   primary or reputable secondary sources, not forum hearsay.
3. SDRTrunk does not bundle `jmbe` (its AMBE/IMBE decoder) — it ships a
   separate "JMBE Creator" the user runs locally, to keep patent liability
   off the main GPL-3.0 app. Confirm this is still accurate for the current
   SDRTrunk release, not a stale description.
4. GNU Radio 4's core is MIT-licensed with a "community stewardship"
   announcement around 2026-05 and claimed momentum through late
   2025/2026. Assess whether GR4 is mature enough in practice (packaging,
   Windows support, real adopters) to justify moving the reassessment
   checkpoint up to NC-3 exit as §12 recommends, or whether that is
   premature given how young the stewardship model still is.
5. SoapySDR (Boost-1.0), liquid-dsp (MIT, GPL-2.0 exposure only if linked
   against FFTW), and DSD-FME (mixed ISC/GPLv2 per-file) — spot-check at
   least one against its actual LICENSE file/README rather than trusting
   the summary.

Also assess: does §12 contradict or weaken anything already fixed in
`PROFESSIONALIZATION_PLAN.md` (Windows-first order, SDRTrunk as fallback,
no RadioScribe relicense)? Does NC-0's exit criteria need an explicit
per-protocol patent-clearance line item, separate from the copyright/SPDX
ledger, given point 2? Should the trunk-recorder idea change the NC-4/NC-5
milestone definitions, or is it better scoped as an NC-0 research spike
that produces a go/no-go decision before NC-4 implementation starts? Is
there a project, license fact, or patent status Claude missed?

Return one report with these sections: (1) verdict — confirmed / partially
confirmed / refuted — on each of the five §12 claims with evidence
checked; (2) concrete edits to this file (section, what to add/change/
remove), not a parallel rewrite; (3) open questions for the owner, only
where the answer materially changes scope, legal exposure, or the NC-0/
NC-1 task list; and (4) a compact `CLAUDE_HANDOFF` block (`verdict`,
`confirmed_claims`, `refuted_or_uncertain_claims`, `plan_edits`,
`owner_decisions`, `next_action`) Claude can act on directly next pass.

Constraints: do not recommend changing RadioScribe's own license without a
specific finding that contradicts the process-isolation approach; preserve
the Windows-then-Linux-then-macOS order and SDRTrunk-as-fallback; treat the
professionalization backlog gate in `README.md` ("Do not start DSD-FME,
GPS, multi-site, or native capture work until this backlog is complete")
as still in force, and note whether Phase 7 *research* (not implementation)
is consistent with that gate.

## Appendix C — feature-integration research pass (Claude, 2026-08-28)

This pass researched what the strongest comparable systems (Trunk Recorder
and its plugin ecosystem, SDRTrunk, SDRangel, OP25/boatbod, the scanner
community's documented failure modes) offer that this plan lacked, and
integrated the results into the body sections. Every change below is already
made in the section named; this appendix is the record of what changed,
where, and why.

| # | Change | Integrated into | Taken from / justified by |
|---|---|---|---|
| C1 | Per-transmission source attribution in call events (ordered source-unit segments with offsets, durations, emergency flag; per-frequency segments with error counts), enabling transcript-segment → radio → personnel attribution | §4.2 (schema), NC-5 (wiring to transcripts) | Trunk Recorder's per-call `srcList`/`freqList` JSON — field-proven for years; uniquely valuable here because RadioScribe already links radios to personnel and transcribes |
| C2 | Event schema verified at NC-1 as sufficient for ecosystem outbound integrations (OpenMHz, Broadcastify Calls, Rdio Scanner, MQTT status, Prometheus metrics) without a v3 bump; shipping adapters stays post-NC-5 | §4.2 | Trunk Recorder 4.0's plugin API and its published plugin roster — these are the integrations users of this class of software expect |
| C3 | New §4.5 Onboarding and discovery: RadioReference system import, control-channel talkgroup discovery with one-click labeling, automatic PPM calibration | §4.5 (new), NC-2 bullet, NC-5 bullet | SDRTrunk's RadioReference import and default-on auto-PPM; discovery workflow from Unitrunker-style system learning |
| C4 | Simulcast LSM/CQPSK decode declared a pass/fail launch requirement for the P25 spike; NC-0 simulcast fixture must come from the owner's actual MARCS-IP simulcast site; engines offering only discriminator-style C4FM fail the spike for this system | §5 (note after matrix), NC-0 fixture bullet | RadioReference: MARCS-IP runs many simulcast sites (Cuyahoga, Columbus, Geauga); community-documented simulcast-distortion failure mode — FM-discriminator paths cannot cleanly decode LSM/CQPSK |
| C5 | MARCS-IP is Phase 2-capable but not Phase 2-enabled → Phase 2 TDMA (and its AMBE-family clearance) explicitly does not gate NC-5 parity for the owner's system | §5 note, NC-5 exit bullet | RadioReference system record for Ohio MARCS-IP |
| C6 | Pre-roll ring buffer per conventional receiver so squelch-detection latency stops clipping the first syllable — the syllable carrying the unit callsign that transcription needs most | NC-3 bullet | Documented squelch-gate-delay problem and ring-buffer remedy (SDRangel buffered-squelch issue, rtl_fm community discussion) |
| C7 | Optional audio-conditioning chain (DC block, speech-band high-pass, AGC/loudness normalization) before transcription, default-on only if A/B fixture runs show measured accuracy gain | NC-3 bullet | Standard practice in every mature receiver chain; tied to this project's "measured, not assumed" rule |
| C8 | Patched/supergroup calls deduplicated to one recording + one transcript with patch membership in metadata | NC-5 bullet | Known duplicate-ingestion trap in trunked recording when a patch grants the same voice event under multiple identities |
| C9 | SmartNet/SmartZone added to legacy row 7 of the support matrix | §5 matrix | Trunk Recorder still ships SmartNet support; installed base persists |

Not adopted, deliberately: live audio streaming from the dashboard, Icecast/
liquidsoap feeds, and hosted-sharing uploads (kept post-NC-5 per the
non-goals list); known-key decryption (explicitly out of scope); GPS/LRRP
location decoding (belongs to the separate GPS roadmap item and needs its own
privacy treatment).

Sources: [Trunk Recorder](https://github.com/TrunkRecorder/trunk-recorder),
[Trunk Recorder plugins](https://trunkrecorder.com/docs/Plugins),
[Trunk Recorder unit-ID recording issue #136](https://github.com/TrunkRecorder/trunk-recorder/issues/136),
[SDRTrunk setup guide (RadioReference import, auto-PPM)](https://policeradioencryption.com/learn/sdrtrunk-setup-guide),
[Ohio MARCS-IP system record](https://www.radioreference.com/db/sid/6643),
[MARCS Cuyahoga simulcast site](https://www.radioreference.com/db/site/16773),
[Simulcast distortion — RadioReference wiki](https://wiki.radioreference.com/index.php/Simulcast_Distortion),
[CQPSK reference](https://gophertrunk.org/reference/cqpsk/),
[SDRangel buffered-squelch issue #160](https://github.com/f4exb/sdrangel/issues/160).
