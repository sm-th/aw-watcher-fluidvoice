"""Read the macOS FluidVoice stores without modifying their contents."""

import json
import logging
import plistlib
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

log = logging.getLogger(__name__)
SUPPORT_DIR = Path.home() / "Library/Application Support/FluidVoice"
PREFERENCES_DIR = Path.home() / "Library/Preferences"
BUNDLE_IDS = ("com.FluidApp.app.debug", "com.FluidApp.app")
APPLE_EPOCH = datetime(2001, 1, 1, tzinfo=UTC)


def preferences(folder: Path) -> Iterator[dict]:
    for bundle in BUNDLE_IDS:
        path = folder / f"{bundle}.plist"
        try:
            with path.open("rb") as file:
                yield plistlib.load(file)
        except FileNotFoundError:
            continue
        except (OSError, ValueError, plistlib.InvalidFileException):
            log.warning("Could not read preferences: %s", path.name)


def preference_history(prefs: list[dict], key: str, kind: str) -> Iterator[dict]:
    for plist in prefs:
        if key not in plist:
            continue
        try:
            rows = json.loads(plist[key])
            if not isinstance(rows, list):
                raise ValueError
        except (TypeError, ValueError):
            log.warning("Could not decode %s history from FluidVoice preferences", kind)
            continue
        yield from rows


def apple_date(value: float) -> datetime:
    return APPLE_EPOCH + timedelta(seconds=value)


def event(start: datetime, duration: float, data: dict) -> dict:
    # ActivityWatch's Python server stores timestamps to millisecond precision.
    return {"timestamp": start.isoformat(timespec="milliseconds"), "duration": duration, "data": data}


def audio_reference(root: Path, filename: str) -> str | None:
    if Path(filename).name != filename or filename in ("", ".", ".."):
        return None
    relative = Path("DictationAudioHistory") / filename
    path = (root / relative).resolve()
    if path.is_relative_to(root) and path.is_file():
        return relative.as_posix()
    return None


def dictation(row: dict, root: Path) -> dict:
    text = row["processedText"]
    raw = row["rawText"]
    preview = " ".join((text or raw).split())
    title = preview if len(preview) <= 80 else preview[:79] + "…"
    data = {
        "title": title or "Dictation",
        "fluidvoice_id": str(UUID(row["id"])),
        "text": text,
        "transcription": raw,
    }
    if row.get("appName"):
        data["app"] = row["appName"]
    duration = 0
    if audio := row.get("audio"):
        duration = max(0, audio["durationMilliseconds"]) / 1000
        data["audio_duration"] = duration
        if path := audio_reference(root, audio["fileName"]):
            data["file_path"] = path
    # Approximate the recording interval by ending it at the saved timestamp.
    # FluidVoice does not retain the actual capture start or end in this record.
    start = apple_date(row["timestamp"]) - timedelta(seconds=duration)
    return event(start, duration, data)


def sqlite_history(path: Path) -> Iterator[dict]:
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
        for key, payload in db.execute("SELECT id, payload FROM history"):
            try:
                row = json.loads(payload)
                if not isinstance(row, dict) or UUID(row["id"]) != UUID(key):
                    raise ValueError
            except (AttributeError, KeyError, TypeError, ValueError):
                log.warning("Skipping an unreadable dictation record in FluidVoice's database")
                continue
            yield row


def dictation_history(root: Path, prefs: list[dict]) -> Iterator[dict]:
    yield from preference_history(prefs, "TranscriptionHistoryEntries", "dictation")
    path = root / "TranscriptionHistory.sqlite3"
    if path.is_file():
        yield from sqlite_history(path)


def speaker_name(segment: dict, speakers: dict) -> str:
    if segment.get("attributionState") not in (None, "assigned"):
        return "Unknown speaker"
    speaker_id = segment.get("speakerID")
    for _ in speakers:
        if speaker_id not in speakers:
            break
        speaker = speakers[speaker_id]
        if not (speaker_id := speaker.get("mergedIntoSpeakerID")):
            return speaker["displayName"]
    return "Unknown speaker"


def offset(segment: dict) -> float:
    time = segment["start"]
    return time["value"] / time["timescale"] if time["timescale"] > 0 else 0


def meeting_transcripts(row: dict) -> tuple[str, str | None]:
    speakers = {item["id"]: item for item in row.get("speakers", [])}
    segments = sorted(
        (s for s in row.get("transcriptSegments", []) if not s.get("isLikelyEcho")),
        key=offset,
    )
    lines, originals = [], []
    for segment in segments:
        label = speaker_name(segment, speakers)
        text = segment["text"]
        original = segment.get("originalText")
        lines.append(f"{label}: {text}")
        originals.append(f"{label}: {original}" if original is not None and original != text else lines[-1])
    return "\n\n".join(lines), "\n\n".join(originals) if originals != lines else None


def meeting_history(root: Path) -> Iterator[dict]:
    for path in sorted((root / "Meetings").glob("*/session.json")):
        try:
            source_id = str(UUID(path.parent.name))
            if not path.resolve().is_relative_to(root):
                continue
            row = json.loads(path.read_bytes())
            if str(UUID(row["id"])) != source_id:
                raise ValueError
            end = row.get("endedAt")
            state = row["state"]
            if end is None and state not in ("completed", "interrupted", "failed"):
                continue
            start = datetime.fromisoformat(row["startedAt"]).astimezone(UTC)
            duration = max(0, (datetime.fromisoformat(end) - start).total_seconds()) if end else 0
            text, raw = meeting_transcripts(row)
            data = {
                "title": row["title"],
                "fluidvoice_id": source_id,
                "state": state,
                "text": text,
                "file_path": path.relative_to(root).as_posix(),
            }
            if raw is not None:
                data["transcription"] = raw
            if (complete := row.get("transcriptIsComplete")) is not None:
                data["transcript_complete"] = complete
            yield event(start, duration, data)
        except FileNotFoundError:
            continue  # FluidVoice removed the session after it was listed.
        except (AttributeError, KeyError, OSError, OverflowError, TypeError, ValueError):
            log.warning("Skipping an unreadable FluidVoice session: %s", path.parent.name)


def file_transcription(row: dict) -> dict:
    return event(apple_date(row["timestamp"]), 0, {
        "title": row.get("customTitle") or row["fileName"],
        "fluidvoice_id": str(UUID(row["id"])),
        "text": row["text"],
        "filename": row["fileName"],
        "audio_duration": row["duration"],
    })


def convert(rows: Iterable[dict], make_event, kind: str) -> Iterator[dict]:
    for row in rows:
        try:
            yield make_event(row)
        except (AttributeError, KeyError, OverflowError, TypeError, ValueError):
            log.warning("Skipping an unreadable FluidVoice %s record", kind)


def history(root: Path, prefs_dir: Path) -> Iterator[tuple[str, Iterable[dict]]]:
    """Yield each lane independently so a failed source doesn't block the others."""
    prefs = list(preferences(prefs_dir))
    if not prefs and not root.is_dir():
        raise FileNotFoundError(f"No FluidVoice history found at {root} or {prefs_dir}")
    yield "meeting", meeting_history(root)
    yield "dictation", convert(dictation_history(root, prefs), lambda row: dictation(row, root), "dictation")
    yield "file", convert(preference_history(prefs, "FileTranscriptionHistoryEntries", "file"), file_transcription, "file")
