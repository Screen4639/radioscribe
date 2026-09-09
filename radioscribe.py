"""RadioScribe: watches a capture-tool recordings folder, transcribes each
call with faster-whisper, and writes a searchable, human-readable log.

Run alongside webapp.py (which reads the same SQLite database) to get the
live web dashboard. Which capture tool's filename convention is understood
is selected via config.yaml's `capture.plugin` (see plugins/).
"""

import argparse
import hashlib
import logging
import logging.handlers
import shutil
import os
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

from faster_whisper import WhisperModel
from faster_whisper.utils import download_model as fw_download_model

import channels
from captureapi import encode_wire_message
from captureclient import CaptureProtocolSession, NativeCallAssembler
from capturesim import DeterministicCaptureSimulator
import location
import logstore
import notifier
import reliability
import personnel
import pidlock
import plugins
import proclaunch
from plugins.base import CapturePlugin, ParsedCall
from rsconfig import get_version, load_config

log = logging.getLogger("radioscribe")

POLL_INTERVAL_SECONDS = 2
FILE_STABLE_SECONDS = 2  # a file must not change size for this long before we read it
WORKER_POLL_INTERVAL_SECONDS = 1  # how often the transcription worker checks for new queued jobs

# Populate by running `python radioscribe.py --download-model --print-hashes`
# once against a download you trust, then pasting the printed dict entry
# here. An empty/missing entry for a model just skips integrity
# verification (with a warning) rather than pretending to secure it --
# never invent a hash here.
#
# large-v3-turbo pinned 2026-08-05: model.bin/tokenizer.json/vocabulary.json
# were fetched by hand via a browser (the automated/proxied path had been
# repeatedly stalling or returning 403s on exactly these two small files --
# see CHANGELOG/memory of the 2026-08-03 incident). model.bin's hash below
# independently matches the content hash huggingface_hub itself recorded
# for this blob during the earlier failed automated attempts (visible in
# its .incomplete cache filenames), which is real corroborating evidence
# the manually-downloaded file is genuine, not substituted.
_PINNED_MODEL_HASHES: dict[str, dict[str, str]] = {
    "large-v3-turbo": {
        "config.json": "b0253ea6c0d3bea6b1e19e91a02acfd3b53f4467362efcb5a3e6b16c9b3a9b7e",
        "model.bin": "e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da",
        "preprocessor_config.json": "7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711",
        "tokenizer.json": "297b13372ac43916285644fb9687add3cc62ee2a1adb60da3dc25cc94c1871fd",
        "vocabulary.json": "c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1",
    },
}


class ModelNotCachedError(RuntimeError):
    """Raised by load_whisper_model() when the configured model isn't fully
    present in the local cache. Live and batch mode never download -- see
    download_and_verify_model() / --download-model, the only code path
    allowed to reach the network for model files."""


def is_hallucination(transcript: str, phrases: list) -> bool:
    lowered = transcript.strip().lower().strip(".! ")
    return any(lowered == phrase.lower() or phrase.lower() in lowered for phrase in phrases)


def transcribe(model: WhisperModel, audio_path: str, whisper_cfg: dict) -> str:
    segments, _info = model.transcribe(
        audio_path,
        beam_size=whisper_cfg.get("beam_size", 5),
        vad_filter=whisper_cfg.get("vad_filter", True),
    )
    return " ".join(seg.text.strip() for seg in segments).strip()


def wait_for_stable_file(path: Path) -> bool:
    """Poll a file's size until it stops changing, so we don't read a call
    SDRTrunk is still writing. Returns False if the file vanished first."""
    last_size = -1
    stable_since = None
    while True:
        try:
            size = path.stat().st_size
        except FileNotFoundError:
            return False

        if size != last_size:
            last_size = size
            stable_since = time.monotonic()
        elif time.monotonic() - stable_since >= FILE_STABLE_SECONDS:
            return True

        time.sleep(0.5)


class LogWriter:
    """Appends formatted lines to a daily transcript log, applying the same
    header/time-grouping rules the dashboard uses (see logstore.compute_display)."""

    def __init__(self, logs_dir: str, logging_cfg: dict, conn):
        self.logs_dir = Path(logs_dir)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.cfg = logging_cfg

        last = logstore.get_last_call(conn)
        self.last_epoch = last["epoch"] if last else None
        self.last_talkgroup = last["talkgroup_id"] if last else None

    def write(self, row: dict) -> None:
        prev = (
            {"epoch": self.last_epoch, "talkgroup_id": self.last_talkgroup}
            if self.last_epoch is not None
            else None
        )
        [display] = logstore.compute_display(
            [row],
            self.cfg["active_window_seconds"],
            self.cfg["header_silence_minutes"],
            prev_row=prev,
        )

        lines = []
        if display["show_header"]:
            lines.append("")
            lines.append(f"--- {row['talkgroup_name']} ---")

        radio_suffix = f"  [{row['radio_id']}]" if self.cfg.get("show_radio_id") and row["radio_id"] else ""
        lines.append(f"[{display['display_time']}] {row['transcript']}{radio_suffix}")

        log_file = self.logs_dir / f"{row['call_date']}.log"
        with log_file.open("a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

        self.last_epoch = row["epoch"]
        self.last_talkgroup = row["talkgroup_id"]


class ProcessLauncher:
    """Generic subprocess launcher/restart-on-exit for whatever capture tool
    config.yaml's `capture.executable` points at (SDRTrunk today; nothing
    here is SDRTrunk-specific)."""

    def __init__(self, cfg: dict, db_dir: Path, show_console: bool = False):
        self.cfg = cfg
        self.db_dir = db_dir
        self.show_console = show_console
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        if not self.cfg.get("auto_launch"):
            return
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _run_loop(self):
        while not self._stop.is_set():
            log.info("Launching capture tool: %s", self.cfg["executable"])
            try:
                proc = subprocess.Popen(
                    [self.cfg["executable"], *self.cfg.get("arguments", [])],
                    creationflags=proclaunch.creation_flags(self.show_console),
                )
                proc.wait()
                log.warning("Capture tool exited with code %s", proc.returncode)
            except OSError as exc:
                log.error("Failed to launch capture tool: %s", exc)

            if pidlock.has_no_restart_flag(self.db_dir):
                log.warning(
                    "Dashboard was shut down with 'keep recording' and the capture tool has now "
                    "exited -- stopping the whole live watcher instead of relaunching it."
                )
                os._exit(0)

            if not self.cfg.get("restart_on_exit") or self._stop.is_set():
                return
            time.sleep(self.cfg.get("restart_delay_seconds", 5))


def _discard_audio(path: Path) -> None:
    """Delete an audio file RadioScribe has decided not to retain (see the
    recording/transcription retention table in the Monitoring Groups plan).
    missing_ok=True because this can run twice for the same file (e.g. a
    duplicate re-scan after a restart) -- already gone is not an error."""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        log.exception("Failed to delete discarded audio file %s", path.name)


def _resolve_talkgroup_name(cfg: dict, talkgroup_id):
    try:
        return cfg["logging"]["talkgroups"].get(int(talkgroup_id), talkgroup_id) if talkgroup_id else "Unknown"
    except (TypeError, ValueError):
        return talkgroup_id


def _build_row(parsed, talkgroup_name, decision: "channels.ChannelDecision", audio_filename: str,
                transcript: str, transcription_state: str) -> dict:
    return {
        "ts": parsed.ts.isoformat(),
        "epoch": parsed.ts.timestamp(),
        "call_date": parsed.ts.strftime("%Y-%m-%d"),
        "call_time": parsed.ts.strftime("%H:%M:%S"),
        "system_name": parsed.system_name,
        "talkgroup_id": parsed.talkgroup_id,
        "talkgroup_name": str(talkgroup_name),
        "radio_id": parsed.radio_id,
        "transcript": transcript,
        "audio_file": audio_filename,
        "channel_id": decision.channel_id,
        "group_id": decision.group_id,
        "priority": decision.priority,
        "transcription_state": transcription_state,
        # Real wall-clock queue-entry time (not the transmission's own
        # `epoch`) -- see logstore.next_queued_call()'s docstring.
        "queued_at": time.time() if transcription_state == "queued" else None,
    }


def _apply_location_and_personnel(row: dict, cfg: dict, location_plugin, app_root: Path | None) -> None:
    coords = (location_plugin or location.NullLocationPlugin()).get_location(row)
    if coords:
        row["latitude"], row["longitude"] = coords

    if app_root and cfg.get("features", {}).get("personnel_enabled", False):
        # talkgroup_id is always a str (parsed straight from the filename);
        # team_talkgroups comes back from yaml as a list of ints -- coerce
        # to strings so the membership check below actually matches.
        team_talkgroup_ids = {str(t) for t in (cfg["logging"].get("team_talkgroups", []) or [])}
        # Fresh read every call, not cached in this long-lived cfg -- the
        # roster file is tiny, and this is what lets a radio reassignment
        # take effect on the very next call with no live-watcher restart.
        roster = personnel.load_roster(app_root)
        assigned_name = personnel.resolve_name(row["radio_id"], row["talkgroup_id"], team_talkgroup_ids, roster)
        if assigned_name:
            row["assigned_name"] = assigned_name


def process_file(
    path: Path,
    model,
    conn,
    log_writer: LogWriter,
    cfg: dict,
    plugin: CapturePlugin,
    channel_index: channels.ChannelIndex,
    check_stability: bool = True,
    location_plugin: location.LocationPlugin | None = None,
    app_root: Path | None = None,
) -> str:
    """Record and/or transcribe one call synchronously, according to its
    resolved monitoring_groups channel (see channels.py), then log it.
    Used by run_batch() -- a one-shot backlog catch-up has no need for the
    live watcher's queued/out-of-band transcription (see _record_file() /
    _transcription_worker() below); it processes everything once, in order,
    unattended, exactly like every release before this feature. Returns a
    status string:

    "transcribed" -- recorded (maybe) and transcribed
    "recorded"    -- kept, but transcribe_enabled is off for its channel
    "discarded"   -- no channel wants this audio; deleted, no history row
    "duplicate", "unrecognized", "empty", "hallucination", "error" -- as before
    """
    parsed = plugin.parse_filename(path.name)
    if parsed is None:
        log.warning("Skipping file with unrecognized name: %s", path.name)
        return "unrecognized"

    if check_stability and not wait_for_stable_file(path):
        return "error"

    decision = channel_index.resolve(parsed.talkgroup_id, parsed.system_name)
    if not decision.recording_enabled and not decision.transcribe_enabled:
        _discard_audio(path)
        return "discarded"

    talkgroup_name = _resolve_talkgroup_name(cfg, parsed.talkgroup_id)

    transcript = ""
    transcribed = False
    if decision.transcribe_enabled:
        try:
            transcript = transcribe(model, str(path), cfg["whisper"])
        except Exception:
            log.exception("Transcription failed for %s", path.name)
            if not decision.recording_enabled:
                _discard_audio(path)  # kept only long enough to attempt transcription
            return "error"

        if not transcript:
            if not decision.recording_enabled:
                _discard_audio(path)
            return "empty"
        if is_hallucination(transcript, cfg["logging"]["hallucination_phrases"]):
            if not decision.recording_enabled:
                _discard_audio(path)
            return "hallucination"
        transcribed = True

    row = _build_row(parsed, talkgroup_name, decision, path.name, transcript, "complete" if transcribed else "off")
    _apply_location_and_personnel(row, cfg, location_plugin, app_root)

    try:
        row_id = logstore.insert_call(conn, row)
    except sqlite3.Error:
        log.exception("Database write failed for %s -- call will be retried if the file reappears", path.name)
        return "error"
    if row_id is None:
        if not decision.recording_enabled:
            _discard_audio(path)
        return "duplicate"  # already processed (e.g. reprocessed after a restart)

    if decision.channel_id:
        logstore.upsert_channel_status(
            conn, decision.channel_id, decision.group_id,
            recording_state="idle",
            transcription_state="complete" if transcribed else "off",
            last_call_id=row_id,
        )

    if not decision.recording_enabled:
        _discard_audio(path)  # transcript (if any) is already saved above

    if transcribed:
        log.info("[%s] %s: %s", row["call_time"], row["talkgroup_name"], transcript)
        try:
            log_writer.write(row)
        except OSError:
            log.exception("Failed to write daily text log for %s (call is still saved in the database)", path.name)
        try:
            notifier.maybe_notify(cfg["notifications"], row["talkgroup_name"], row["talkgroup_id"], transcript)
        except Exception:
            log.exception("Notification dispatch failed for %s", path.name)
        return "transcribed"

    log.info("[%s] %s: (recorded, transcription off for this channel)", row["call_time"], row["talkgroup_name"])
    return "recorded"


def _record_file(
    path: Path,
    conn,
    cfg: dict,
    plugin: CapturePlugin,
    channel_index: channels.ChannelIndex,
    location_plugin: location.LocationPlugin | None = None,
    app_root: Path | None = None,
    parsed_override: ParsedCall | None = None,
    already_stable: bool = False,
) -> str:
    """Watcher-thread half of the live pipeline: parse the filename, resolve
    its channel, apply the retention policy, and insert a pending calls row
    immediately -- so the audio is queryable/playable via /api/audio right
    away. If transcription is enabled for this channel, the row is left at
    transcription_state='queued' for _transcription_worker() to pick up
    later, out-of-band; this function never calls Whisper and never blocks
    on it, which is what keeps recording independent of a busy transcription
    backlog (see the Monitoring Groups plan, "recording independent of
    Whisper"). Returns a status string: "queued", "recorded", "discarded",
    "duplicate", "unrecognized", "error"."""
    parsed = parsed_override if parsed_override is not None else plugin.parse_filename(path.name)
    if parsed is None:
        log.warning("Skipping file with unrecognized name: %s", path.name)
        return "unrecognized"

    if not already_stable and not wait_for_stable_file(path):
        return "error"

    decision = channel_index.resolve(parsed.talkgroup_id, parsed.system_name)
    if not decision.recording_enabled and not decision.transcribe_enabled:
        _discard_audio(path)
        return "discarded"

    talkgroup_name = _resolve_talkgroup_name(cfg, parsed.talkgroup_id)
    transcription_state = "queued" if decision.transcribe_enabled else "off"
    row = _build_row(parsed, talkgroup_name, decision, path.name, "", transcription_state)
    _apply_location_and_personnel(row, cfg, location_plugin, app_root)

    try:
        row_id = logstore.insert_pending_call(conn, row)
    except sqlite3.Error:
        log.exception("Database write failed for %s -- call will be retried if the file reappears", path.name)
        return "error"
    if row_id is None:
        if not decision.recording_enabled:
            _discard_audio(path)
        return "duplicate"

    if decision.channel_id:
        logstore.upsert_channel_status(
            conn, decision.channel_id, decision.group_id,
            recording_state="idle", transcription_state=transcription_state, last_call_id=row_id,
        )

    if not decision.transcribe_enabled:
        if not decision.recording_enabled:
            _discard_audio(path)
        return "recorded"

    return "queued"


def run_native_simulator_once(cfg: dict, plugin: CapturePlugin, app_root: Path | None = None) -> str:
    """Exercise protocol v2 through the real call-routing/queue boundary.

    This opt-in NC-1 source creates one silent WAV fixture and exits. It never
    opens SDR hardware, starts SDRTrunk, or claims production native support.
    """
    recordings_dir = Path(cfg["paths"]["recordings_dir"])
    wait_for_recordings_dir(recordings_dir)
    conn = logstore.connect(cfg["paths"]["db_path"])
    channel_index = channels.ChannelIndex(cfg.get("monitoring_groups", []))
    simulator = DeterministicCaptureSimulator()
    simulator.start()
    session = CaptureProtocolSession()
    assembler = NativeCallAssembler(recordings_dir)
    result = "nothing"
    try:
        for original in simulator.events():
            event = session.accept(encode_wire_message(original))
            if event is None:
                continue
            completed = assembler.consume(event)
            if completed is None:
                continue
            started = completed.started
            parsed = ParsedCall(
                ts=started.occurred_at.astimezone().replace(tzinfo=None),
                system_name=started.system_name or "RadioScribe Simulator",
                talkgroup_id=started.talkgroup_id or "0",
                radio_id=started.radio_id,
            )
            result = _record_file(
                completed.audio_path,
                conn,
                cfg,
                plugin,
                channel_index,
                app_root=app_root,
                parsed_override=parsed,
                already_stable=True,
            )
        log.info("Native simulator completed with result: %s", result)
        return result
    finally:
        simulator.stop()


def _transcribe_queued_call(
    row,
    model,
    conn,
    log_writer: LogWriter,
    cfg: dict,
    channel_index: channels.ChannelIndex,
    recordings_dir: Path,
) -> None:
    """Worker-thread half of the live pipeline: transcribe one already-queued
    call (picked by logstore.next_queued_call()) and finish its row. This is
    the only function that calls Whisper in live mode -- exactly one call is
    in flight at a time, on the one shared model, no matter how many
    channels are feeding the queue."""
    call_id = row["id"]
    audio_path = recordings_dir / row["audio_file"]
    decision = channel_index.resolve(row["talkgroup_id"], row["system_name"])

    logstore.mark_transcribing(conn, call_id)
    if row["channel_id"]:
        logstore.upsert_channel_status(conn, row["channel_id"], row["group_id"], transcription_state="transcribing")

    try:
        transcript = transcribe(model, str(audio_path), cfg["whisper"])
    except Exception as exc:
        log.exception("Transcription failed for %s (call id %s)", row["audio_file"], call_id)
        reliability_cfg = cfg.get("reliability", {})
        max_retries = int(reliability_cfg.get("max_transcription_retries", 3))
        retry_count = int(row["retry_count"] or 0)
        if isinstance(exc, (FileNotFoundError, PermissionError)):
            logstore.quarantine_call(conn, call_id, str(exc))
        elif retry_count < max_retries:
            delay = int(reliability_cfg.get("retry_base_seconds", 5)) * (2 ** retry_count)
            logstore.schedule_retry(conn, call_id, str(exc), delay)
        else:
            logstore.mark_transcription_failed(conn, call_id, str(exc))
        _refresh_channel_backlog_status(conn, row["channel_id"], row["group_id"], failed=True)
        return

    if not transcript or is_hallucination(transcript, cfg["logging"]["hallucination_phrases"]):
        # Noise -- matches the legacy behavior of never logging these at all.
        logstore.delete_call(conn, call_id)
        if not decision.recording_enabled:
            _discard_audio(audio_path)
        _refresh_channel_backlog_status(conn, row["channel_id"], row["group_id"])
        return

    logstore.complete_call(conn, call_id, transcript)
    if not decision.recording_enabled:
        _discard_audio(audio_path)  # transcript is already saved above

    log.info("[%s] %s: %s", row["call_time"], row["talkgroup_name"], transcript)
    completed_row = dict(row)
    completed_row["transcript"] = transcript
    try:
        log_writer.write(completed_row)
    except OSError:
        log.exception("Failed to write daily text log for %s (call is still saved in the database)", row["audio_file"])
    try:
        notifier.maybe_notify(cfg["notifications"], row["talkgroup_name"], row["talkgroup_id"], transcript)
    except Exception:
        log.exception("Notification dispatch failed for %s", row["audio_file"])

    if row["channel_id"]:
        logstore.upsert_channel_status(conn, row["channel_id"], row["group_id"], last_call_id=call_id)
    _refresh_channel_backlog_status(conn, row["channel_id"], row["group_id"])


def _refresh_channel_backlog_status(
    conn, channel_id: str | None, group_id: str | None, failed: bool = False,
) -> None:
    """Re-derive this channel's status-strip row from the calls table itself
    rather than trusting whatever last_call_id was optimistically set to at
    queue time -- a queued call can still turn out to be noise (empty
    transcript / hallucination) and get deleted by delete_call(), which would
    otherwise leave last_call_id pointing at a row that no longer exists
    (upsert_channel_status's COALESCE only ever fills in a missing value, it
    can't clear a stale one back to NULL)."""
    if not channel_id:
        return
    still_queued = logstore.has_queued_calls(conn, channel_id)
    state = "queued" if still_queued else ("failed" if failed else "idle")
    conn.execute(
        "UPDATE channel_status SET last_call_id = ?, transcription_state = ?, updated_epoch = ? WHERE channel_id = ?",
        (logstore.latest_call_id_for_channel(conn, channel_id),
         state,
         time.time(), channel_id),
    )
    conn.commit()


def _transcription_worker(cfg: dict, model, stop: threading.Event, app_root: Path | None) -> None:
    """The single Whisper consumer for live mode -- pulls the next job from
    the shared priority queue (logstore.next_queued_call) and processes it,
    one at a time, regardless of how many channels are feeding the queue.
    Runs on its own SQLite connection (WAL mode supports this -- see
    logstore.py's module docstring) so a Whisper-busy backlog here never
    blocks the watcher thread from continuing to record new calls."""
    conn = logstore.connect(cfg["paths"]["db_path"])
    requeued = logstore.requeue_stuck_transcriptions(conn)
    if requeued:
        log.warning("Requeued %d call(s) left 'transcribing' by a previous run", requeued)

    log_writer = LogWriter(cfg["paths"]["logs_dir"], cfg["logging"], conn)
    recordings_dir = Path(cfg["paths"]["recordings_dir"])
    channel_index = channels.ChannelIndex(cfg.get("monitoring_groups", []))
    max_wait = cfg.get("transcription", {}).get("max_secondary_wait_seconds", 60)

    while not stop.is_set():
        try:
            row = logstore.next_queued_call(conn, max_wait)
        except Exception:
            log.exception("Failed to fetch next queued call -- worker will retry")
            time.sleep(WORKER_POLL_INTERVAL_SECONDS)
            continue
        if row is None:
            time.sleep(WORKER_POLL_INTERVAL_SECONDS)
            continue
        try:
            _transcribe_queued_call(row, model, conn, log_writer, cfg, channel_index, recordings_dir)
        except Exception:
            log.exception("Unexpected error transcribing call id %s -- continuing", row["id"])
            try:
                logstore.mark_transcription_failed(conn, row["id"])
                _refresh_channel_backlog_status(
                    conn, row["channel_id"], row["group_id"], failed=True,
                )
            except Exception:
                log.exception("Failed to mark call id %s as failed after an unexpected error", row["id"])


def wait_for_recordings_dir(recordings_dir: Path, retry_seconds: int = 10) -> None:
    """Block until recordings_dir exists (or can be created). On a machine
    that auto-starts at boot, a removable drive or network share may not be
    mounted yet -- retry instead of crashing immediately."""
    warned = False
    while True:
        try:
            recordings_dir.mkdir(parents=True, exist_ok=True)
            return
        except OSError as exc:
            if not warned:
                log.warning(
                    "Recordings folder %s is not accessible yet (%s) -- retrying every %ss",
                    recordings_dir, exc, retry_seconds,
                )
                warned = True
            time.sleep(retry_seconds)


def load_whisper_model(cfg: dict) -> WhisperModel:
    """Loads the configured Whisper model from the local cache only -- this
    never touches the network. If the model isn't fully cached (first run,
    a cleared/changed whisper_model_dir, or an interrupted prior download),
    raises ModelNotCachedError instead of silently falling back to a
    download: a network hiccup here must never block the live watcher or a
    batch run, since faster_whisper/huggingface_hub has no timeout of its
    own and this used to be able to hang for the rest of the process's life
    (see CHANGELOG). Use --download-model to fetch/verify the model."""
    whisper_cfg = cfg["whisper"]
    try:
        model = WhisperModel(
            whisper_cfg["model"],
            device=whisper_cfg["device"],
            compute_type=whisper_cfg["compute_type"],
            download_root=cfg["paths"]["whisper_model_dir"],
            local_files_only=True,
        )
    except Exception as exc:
        raise ModelNotCachedError(
            f"Whisper model '{whisper_cfg['model']}' is not fully downloaded to "
            f"{cfg['paths']['whisper_model_dir']}. Run 'python radioscribe.py "
            f"--download-model' to fetch and verify it, then start RadioScribe again."
        ) from exc
    log.info("Loaded Whisper model '%s' from local cache (no network used)", whisper_cfg["model"])
    return model


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _hash_model_files(model_dir: Path) -> dict:
    """sha256 of every regular file in a resolved model snapshot directory
    (model.bin, tokenizer.json, vocabulary.json, config.json,
    preprocessor_config.json), keyed by filename."""
    return {
        f.name: _sha256_file(f)
        for f in sorted(model_dir.iterdir())
        if f.is_file()
    }


def _verify_model_integrity(model_dir: Path, model_name: str) -> None:
    """Checked against a hash pinned in this file (_PINNED_MODEL_HASHES),
    never against a hash fetched over the same network the download just
    used -- that would defend against nothing. Skips (with a warning),
    rather than fails, when no pin exists yet for this model."""
    pinned = _PINNED_MODEL_HASHES.get(model_name)
    if not pinned:
        log.warning(
            "No pinned checksum recorded for model '%s' -- skipping integrity "
            "verification. Run --download-model --print-hashes and pin the "
            "printed values in _PINNED_MODEL_HASHES once you trust this download.",
            model_name,
        )
        return

    actual = _hash_model_files(model_dir)
    mismatches = {
        name: {"expected": expected, "actual": actual.get(name, "<missing>")}
        for name, expected in pinned.items()
        if actual.get(name) != expected
    }
    if mismatches:
        raise RuntimeError(
            f"Model '{model_name}' failed integrity verification against the pinned "
            f"checksum -- refusing to use it. Mismatched file(s): {mismatches}. This "
            f"could mean a corrupted download or a tampered network path; don't retry "
            f"blindly, and don't remove the pin to work around this."
        )
    log.info("Verified %d model file(s) against pinned checksums for '%s'", len(pinned), model_name)


def download_and_verify_model(cfg: dict, print_hashes: bool = False) -> None:
    """The only code path in RadioScribe allowed to reach the network for
    model files. Downloads (or, if already fully cached, just verifies) the
    configured Whisper model, checks it against a pinned checksum, and does
    a final load to confirm ctranslate2 can actually use it."""
    whisper_cfg = cfg["whisper"]
    model_name = whisper_cfg["model"]

    log.info("Downloading/verifying Whisper model '%s' from Hugging Face Hub "
              "(this needs network access)...", model_name)
    model_dir = Path(fw_download_model(
        model_name,
        local_files_only=False,
        cache_dir=cfg["paths"]["whisper_model_dir"],
    ))
    log.info("Download complete: %s", model_dir)

    if print_hashes:
        hashes = _hash_model_files(model_dir)
        print(f"_PINNED_MODEL_HASHES[{model_name!r}] = {hashes!r}")
        log.info("Printed hashes for '%s' -- pin them in _PINNED_MODEL_HASHES if you trust this download.", model_name)
        return

    _verify_model_integrity(model_dir, model_name)

    # Confirm it actually loads via the same offline path load_whisper_model()
    # uses, so a successful --download-model run is a real guarantee the next
    # live/batch start will succeed with no network access.
    WhisperModel(
        model_name,
        device=whisper_cfg["device"],
        compute_type=whisper_cfg["compute_type"],
        download_root=cfg["paths"]["whisper_model_dir"],
        local_files_only=True,
    )
    log.info("Model '%s' downloaded and verified -- RadioScribe can now start fully offline.", model_name)


def _load_model_or_notify(cfg: dict) -> WhisperModel:
    """Wraps load_whisper_model() so a missing/incomplete model -- the
    2026-08-03 failure mode -- is always logged AND pushed through the
    notification channels, not just left for someone to notice by reading
    the log after the fact. Shared by watch_recordings() and run_batch()."""
    try:
        return load_whisper_model(cfg)
    except ModelNotCachedError as exc:
        log.error(str(exc))
        try:
            notifier.notify_system_alert(cfg["notifications"], "RadioScribe startup failed", str(exc))
        except Exception:
            log.exception("Failed to send startup-failure notification")
        raise


def _record_new_files(current: dict, seen: set, conn, cfg: dict, plugin: CapturePlugin,
                      channel_index: channels.ChannelIndex, app_root: Path | None = None) -> None:
    """Process one watcher snapshot, retaining failures for the next poll."""
    for name, path in sorted(current.items()):
        if name in seen:
            continue
        try:
            status = _record_file(path, conn, cfg, plugin, channel_index, app_root=app_root)
            # A transient stability/DB failure must be retried on the next
            # poll. Every terminal outcome can safely be marked seen,
            # including duplicate, discarded, and unrecognized.
            if status != "error":
                seen.add(name)
        except Exception:
            log.exception("Unexpected error recording %s -- continuing to watch for new calls", name)


def watch_recordings(
    cfg: dict, plugin: CapturePlugin, app_root: Path | None = None, shutdown: threading.Event | None = None
) -> None:
    """Live mode: a fast watcher loop that only records (never blocks on
    Whisper), plus a separate transcription-worker thread that drains the
    shared priority queue those recordings feed into. See _record_file() and
    _transcription_worker() -- this split is what makes recording/monitoring
    independent of a busy Whisper backlog while keeping exactly one Whisper
    model/invocation at a time (the live.pid single-instance lock in main()
    still guarantees only one of *this whole process* ever runs)."""
    recordings_dir = Path(cfg["paths"]["recordings_dir"])
    wait_for_recordings_dir(recordings_dir)
    db_dir = Path(cfg["paths"]["db_path"]).parent

    conn = logstore.connect(cfg["paths"]["db_path"])
    model = _load_model_or_notify(cfg)
    channel_index = channels.ChannelIndex(cfg.get("monitoring_groups", []))

    stop_worker = threading.Event()
    worker_thread = threading.Thread(
        target=_transcription_worker, args=(cfg, model, stop_worker, app_root), daemon=True,
    )
    worker_thread.start()

    seen = logstore.known_audio_files(conn)
    log.info("Watching %s for new recordings (%s)...", recordings_dir, plugin.name)

    shutdown = shutdown or threading.Event()
    last_retention = 0.0
    try:
        while not shutdown.is_set():
            if pidlock.stop_requested(db_dir):
                # See pidlock.request_stop: an inter-process taskkill can't
                # reach a headless watcher on Windows, so this flag file --
                # not the SIGTERM handler above -- is what actually delivers
                # a dashboard-initiated stop to this loop.
                log.info("Stop requested via flag file", extra={"event": "shutdown.requested"})
                shutdown.set()
                continue

            # Runs before the low-disk pause below (not after it, like the
            # rest of this loop body) -- retention is the mechanism that can
            # actually reclaim space, so pausing intake must never also
            # starve it of its daily chance to run, or a low-disk condition
            # with a configured retention policy could never self-resolve.
            if time.time() - last_retention >= 86400:
                try:
                    reliability.apply_retention(cfg)
                except Exception:
                    log.exception("Scheduled retention failed", extra={"event": "retention.failed"})
                last_retention = time.time()

            free_mb = shutil.disk_usage(recordings_dir).free / 1024 / 1024
            if free_mb < int(cfg.get("reliability", {}).get("low_disk_mb", 1024)):
                log.critical(
                    "Recording intake paused: %.1f MiB free is below the configured threshold",
                    free_mb, extra={"event": "disk.intake_paused"},
                )
                shutdown.wait(POLL_INTERVAL_SECONDS)
                continue
            try:
                current = {p.name: p for p in plugin.discover(recordings_dir)}
            except OSError as exc:
                log.error("Could not list recordings folder: %s", exc)
                time.sleep(POLL_INTERVAL_SECONDS)
                continue

            _record_new_files(current, seen, conn, cfg, plugin, channel_index, app_root)
            shutdown.wait(POLL_INTERVAL_SECONDS)
    finally:
        stop_worker.set()
        drain_seconds = int(cfg.get("reliability", {}).get("shutdown_drain_seconds", 30))
        worker_thread.join(timeout=drain_seconds)
        if worker_thread.is_alive():
            log.warning("Shutdown drain timeout reached; in-flight work remains checkpointed")


def run_batch(cfg: dict, plugin: CapturePlugin, batch_dir: Path, check_stability: bool, app_root: Path | None = None) -> None:
    """Process every not-yet-seen file in batch_dir once, then return (no
    infinite polling loop). Used for catching up on a backlog of previously
    recorded audio."""
    if not batch_dir.is_dir():
        log.error("Batch directory does not exist: %s", batch_dir)
        sys.exit(1)

    conn = logstore.connect(cfg["paths"]["db_path"])
    log_writer = LogWriter(cfg["paths"]["logs_dir"], cfg["logging"], conn)
    model = _load_model_or_notify(cfg)
    channel_index = channels.ChannelIndex(cfg.get("monitoring_groups", []))

    seen = logstore.known_audio_files(conn)
    files = [p for p in plugin.discover(batch_dir) if p.name not in seen]
    log.info("Batch mode: %d file(s) to process in %s (%s)", len(files), batch_dir, plugin.name)

    counts: dict[str, int] = {}
    for path in files:
        try:
            status = process_file(
                path, model, conn, log_writer, cfg, plugin, channel_index,
                check_stability=check_stability, app_root=app_root,
            )
        except Exception:
            log.exception("Unexpected error processing %s", path.name)
            status = "error"
        counts[status] = counts.get(status, 0) + 1

    summary = ", ".join(f"{n} {status}" for status, n in sorted(counts.items())) or "nothing to do"
    log.info("Batch complete: %d file(s) found, %s", len(files), summary)


def add_diagnostics_file_handler(logs_dir, filename: str = "radioscribe_app.log"):
    """A rotating diagnostics log (distinct from the daily call-transcript
    logs) so failures are visible even when running headlessly with no
    attached console -- including under pythonw.exe, where sys.stdout/stderr
    are literally None (not just redirected), so logging.basicConfig()'s
    console handler silently drops everything. Returns the handler, or None
    if it couldn't be attached (e.g. an unwritable fallback location) --
    callers should degrade gracefully, since this may run before config has
    even loaded successfully."""
    try:
        path = Path(logs_dir)
        path.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            path / filename, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        handler.setFormatter(reliability.RedactingJsonFormatter())
        logging.getLogger().addHandler(handler)
        return handler
    except OSError:
        return None


def main():
    parser = argparse.ArgumentParser(description="RadioScribe transcription pipeline")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--version", action="version", version=f"RadioScribe {get_version()}")
    parser.add_argument(
        "--batch", action="store_true",
        help="Process a folder of previously recorded audio once, then exit, instead of watching live.",
    )
    parser.add_argument(
        "--batch-dir", default=None,
        help="Folder to process in --batch mode (default: paths.recordings_dir from config.yaml).",
    )
    parser.add_argument(
        "--no-stability-check", action="store_true",
        help="Skip waiting for each file's size to stabilize before reading it. Only safe if --batch-dir "
             "is a genuinely static archive, not a folder a capture tool might still be writing to.",
    )
    parser.add_argument(
        "--download-model", action="store_true",
        help="Download (or verify) the configured whisper.model from Hugging Face Hub, then exit. "
             "This is the only RadioScribe invocation that touches the network for model files -- "
             "live and batch mode always run fully offline against the local model cache and fail "
             "immediately (instead of downloading) if it's missing or incomplete.",
    )
    parser.add_argument(
        "--print-hashes", action="store_true",
        help="With --download-model, print a _PINNED_MODEL_HASHES entry for the downloaded model "
             "instead of verifying/loading it. Only pin the output if you trust this download.",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    # Attach a fallback file handler before anything else can fail, so a
    # config-load failure is never silent -- with the console hidden
    # (pythonw.exe), the console-only basicConfig() handler above reaches no
    # one.
    fallback_logs_dir = Path(__file__).parent / "logs"
    bootstrap_handler = add_diagnostics_file_handler(fallback_logs_dir)
    log.info("RadioScribe %s starting up", get_version())

    # HF_HUB_OFFLINE must be set in the environment before this process (and
    # therefore before huggingface_hub is imported) starts -- it's read into
    # a module-level constant at import time, so setting it later in-process
    # would silently do nothing. Logging what was actually observed means a
    # launcher script that's missing this ends up in the log instead of the
    # guarantee just quietly not existing.
    log.info("HF_HUB_OFFLINE observed as: %s (set this in the launcher/supervisor script's "
              "environment, not in Python, if it's missing here)", os.environ.get("HF_HUB_OFFLINE", "<unset>"))

    try:
        cfg = load_config(args.config)
    except Exception:
        log.exception("Failed to load config from %s -- cannot continue", args.config)
        sys.exit(1)

    app_root = Path(args.config).resolve().parent

    real_logs_dir = Path(cfg["paths"]["logs_dir"])
    if bootstrap_handler is not None and real_logs_dir.resolve() != fallback_logs_dir.resolve():
        logging.getLogger().removeHandler(bootstrap_handler)
        bootstrap_handler.close()
        add_diagnostics_file_handler(real_logs_dir)
    elif bootstrap_handler is None:
        add_diagnostics_file_handler(real_logs_dir)

    # PID paths are needed by --download-model too (mutual exclusion against
    # a running live watcher/batch scan), so compute them before the
    # capture-plugin block below -- --download-model doesn't need a plugin
    # at all and shouldn't fail on an unrelated/unimplemented one.
    db_dir = Path(cfg["paths"]["db_path"]).parent
    live_pid_path = db_dir / "live.pid"
    batch_pid_path = db_dir / "batch.pid"
    download_pid_path = db_dir / "download.pid"

    if args.download_model:
        running = pidlock.read_running_pid(live_pid_path)
        if running:
            log.error("The live watcher (PID %d) is running -- stop it before downloading a model", running)
            sys.exit(1)
        running = pidlock.read_running_pid(batch_pid_path)
        if running:
            log.error("A batch scan (PID %d) is running -- wait for it to finish before downloading a model", running)
            sys.exit(1)
        running = pidlock.read_running_pid(download_pid_path)
        if running:
            log.error("A model download (PID %d) is already running", running)
            sys.exit(1)

        pidlock.write_pid(download_pid_path)
        try:
            download_and_verify_model(cfg, print_hashes=args.print_hashes)
        except Exception:
            log.exception("Model download/verification failed")
            sys.exit(1)
        finally:
            pidlock.remove_pid(download_pid_path)
        sys.exit(0)

    try:
        plugin_cls = plugins.get_plugin(cfg["capture"]["plugin"])
    except (ValueError, plugins.CapturePluginError):
        log.exception("Invalid capture.plugin in config")
        sys.exit(1)
    plugin = plugin_cls(cfg["capture"])
    if not plugin.implemented:
        log.error("capture.plugin '%s' is not implemented yet -- see plugins/%s.py", plugin.name, plugin.name.replace("-", ""))
        sys.exit(1)

    # The live watcher and a batch scan must never run at the same time --
    # both would load a separate whisper model and compete for the same CPU
    # cores. Enforced here (not just in whatever triggers a scan) so it holds
    # whether batch mode is started from the dashboard, the CLI, or a script.
    if args.batch:
        running = pidlock.read_running_pid(live_pid_path)
        if running:
            log.error("The live watcher (PID %d) is running -- stop it before scanning; "
                      "only one can run at a time", running)
            sys.exit(1)
        running = pidlock.read_running_pid(batch_pid_path)
        if running:
            log.error("A batch scan (PID %d) is already running", running)
            sys.exit(1)

        batch_dir = Path(args.batch_dir) if args.batch_dir else Path(cfg["paths"]["recordings_dir"])
        pidlock.write_pid(batch_pid_path)
        try:
            run_batch(cfg, plugin, batch_dir, check_stability=not args.no_stability_check, app_root=app_root)
        except ModelNotCachedError:
            # Already logged and notified inside _load_model_or_notify() --
            # just exit cleanly instead of an uncaught-exception traceback.
            sys.exit(1)
        finally:
            pidlock.remove_pid(batch_pid_path)
        sys.exit(0)

    running = pidlock.read_running_pid(batch_pid_path)
    if running:
        log.error("A batch scan (PID %d) is running -- wait for it to finish before "
                  "starting live watching; only one can run at a time", running)
        sys.exit(1)
    running = pidlock.read_running_pid(live_pid_path)
    if running:
        log.error("RadioScribe is already running (PID %d) -- not starting a second live watcher "
                  "(it would launch a second capture-tool instance too)", running)
        sys.exit(1)

    if cfg["capture"].get("mode", "file") == "native_simulator":
        pidlock.write_pid(live_pid_path)
        try:
            run_native_simulator_once(cfg, plugin, app_root=app_root)
        finally:
            pidlock.remove_pid(live_pid_path)
        return

    pidlock.clear_no_restart_flag(db_dir)  # a fresh start always resumes normal restart_on_exit behavior
    pidlock.clear_stop_request(db_dir)  # a stale flag from a previous run must never stop this one immediately

    show_console = cfg.get("debug", {}).get("show_console", False)
    launcher = ProcessLauncher(cfg["capture"], db_dir, show_console=show_console)
    launcher.start()

    pidlock.write_pid(live_pid_path)
    shutdown = threading.Event()
    import signal
    def _request_shutdown(_signum, _frame):
        log.info("Graceful shutdown requested", extra={"event": "shutdown.requested"})
        shutdown.set()
    signal.signal(signal.SIGINT, _request_shutdown)
    signal.signal(signal.SIGTERM, _request_shutdown)
    try:
        watch_recordings(cfg, plugin, app_root=app_root, shutdown=shutdown)
        launcher.stop()
    except KeyboardInterrupt:
        log.info("Shutting down.")
        launcher.stop()
        sys.exit(0)
    except Exception:
        log.exception("Fatal error -- exiting so the process supervisor can restart")
        launcher.stop()
        sys.exit(1)
    finally:
        pidlock.remove_pid(live_pid_path)


if __name__ == "__main__":
    main()
