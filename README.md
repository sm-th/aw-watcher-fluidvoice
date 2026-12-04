# aw-watcher-fluidvoice

A macOS [ActivityWatch](https://activitywatch.net/) watcher for saved [FluidVoice](https://github.com/altic-dev/FluidVoice) speech history. It backfills existing records and picks up new dictations, meetings, and file transcriptions as FluidVoice saves them.

## Install from GitHub with Nix

On each Mac that runs FluidVoice and ActivityWatch, install directly from the public `main` branch. No GitHub login, SSH key, local clone, wheel, or separately installed Python is required.

```sh
nix profile add git+https://github.com/sm-th/aw-watcher-fluidvoice
```

If flakes aren't enabled, add `--extra-experimental-features 'nix-command flakes'` after `nix`. On older Nix versions, use `profile install` instead of `profile add`. Start ActivityWatch and run `aw-watcher-fluidvoice --once` to backfill and verify the installation.

### Update

```sh
nix profile upgrade aw-watcher-fluidvoice
```

Restart the watcher after upgrading (quit and reopen ActivityWatch if it manages the watcher).

### Start automatically

Classic ActivityWatch 0.14.3 searches `~/.local/bin` even when it starts from Finder. If the watcher is not listed in **Modules**, link the executable from your Nix profile there:

```sh
mkdir -p "$HOME/.local/bin"
ln -s "$HOME/.nix-profile/bin/aw-watcher-fluidvoice" "$HOME/.local/bin/aw-watcher-fluidvoice"
```

If your profile is elsewhere, use its executable path as the link target. Link to the profile, not to a versioned `/nix/store` path. Reopen ActivityWatch and enable **Modules → system → aw-watcher-fluidvoice**, then turn on **Start at login**. Don't run a separate LaunchAgent for the same watcher.

## Run from source

Start ActivityWatch, then run from this directory with Python 3.11 or later. No runtime dependencies or recording permissions are required.

```sh
python3 -m aw_watcher_fluidvoice --once  # backfill and exit
python3 -m aw_watcher_fluidvoice         # backfill, then poll every 60 seconds
```

Use `--interval SECONDS` to change the polling interval or `--port PORT` for a different local ActivityWatch port. If the local server requires a bearer token, set `AW_API_KEY` in the watcher's environment.

## View your speech history

Open [Timeline → List](http://127.0.0.1:5600/#/timeline), choose a date range, and filter by the `aw-watcher-fluidvoice` client. Use **List** to see short and point events; the chart can hide them. Open a bucket in [Raw Data](http://127.0.0.1:5600/#/buckets) for the full text and source fields.

| Lane | When it appears | Text and file identity |
| --- | --- | --- |
| `fluidvoice-meeting` | From meeting start to end; a closed meeting can appear before its transcript is ready | Speaker-labeled transcript, original wording if edited, and relative path to `session.json` |
| `fluidvoice-dictation` | Recorded duration, ending approximately at the save time; a point event if duration is unknown | Final text, raw transcription, target app if recorded, and relative audio path if the recording is still available |
| `fluidvoice-file` | At the timestamp FluidVoice saved the result | Transcript and original filename; FluidVoice's history does not retain the source path |

Every event has a stable `fluidvoice_id` from FluidVoice. Resolve `file_path` against `~/Library/Application Support/FluidVoice` (or `--fluidvoice-dir`); it is not a web link. `audio_duration`, when present, gives the media length in seconds.

For future dictation durations, enable **Save Audio With History** in FluidVoice. The watcher uses the saved recording length, not transcription processing time. FluidVoice does not store exact capture times for these entries, so the interval is placed immediately before the save timestamp. Already-imported dictations with duration metadata update in place on the next import. File transcriptions remain point events at the time their results were saved.

## Source and retention

The watcher reads FluidVoice's [dictation database](https://github.com/altic-dev/FluidVoice/blob/v1.6.13/Sources/Fluid/Persistence/TranscriptionHistoryDatabase.swift) and [meeting manifests](https://github.com/altic-dev/FluidVoice/blob/v1.6.13/Sources/Fluid/Services/Meeting/MeetingSessionStore.swift) from Application Support and [file-transcription history](https://github.com/altic-dev/FluidVoice/blob/v1.6.13/Sources/Fluid/Persistence/FileTranscriptionHistoryStore.swift) and legacy dictation history from `~/Library/Preferences`. Use `--fluidvoice-dir` and `--preferences-dir` together to import a snapshot instead of your live stores.

Only saved records are available: for dictations, enable **Save Transcription History** in FluidVoice. Nothing is captured by this watcher. Run one watcher per ActivityWatch instance. Re-running the import does not duplicate events, and newly completed or edited transcripts update the existing event. Deleting a record from FluidVoice does not delete the ActivityWatch copy.

**Privacy:** The watcher sends text and file references only to `127.0.0.1`; it never uploads audio or sends absolute filesystem paths. ActivityWatch exports and any configured sync can still include the full transcripts and file references.
