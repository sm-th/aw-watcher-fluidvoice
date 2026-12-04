import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from aw_watcher_fluidvoice.history import history


class DictationDurationTest(unittest.TestCase):
    def test_uses_recording_length_and_not_processing_time(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            records = [
                {
                    "id": "949c925d-a211-4ef9-bb46-c3dba7c6c8bd",
                    "timestamp": 86400.5,
                    "rawText": "test phrase",
                    "processedText": "Test phrase.",
                    "transcriptionDurationMilliseconds": 240,
                    "audio": {"fileName": "missing.wav", "durationMilliseconds": 1750},
                },
                {
                    "id": "ada121af-6a94-4e75-8da1-cf07ee593526",
                    "timestamp": 86410,
                    "rawText": "unknown duration",
                    "processedText": "Unknown duration.",
                    "transcriptionDurationMilliseconds": 500,
                },
            ]
            with closing(sqlite3.connect(root / "TranscriptionHistory.sqlite3")) as db, db:
                db.execute("CREATE TABLE history (id TEXT PRIMARY KEY, payload BLOB NOT NULL)")
                db.executemany("INSERT INTO history VALUES (?, ?)", ((row["id"], json.dumps(row)) for row in records))

            lanes = dict(history(root, root))
            events = {event["data"]["fluidvoice_id"]: event for event in lanes["dictation"]}
            recorded = events[records[0]["id"]]
            unknown = events[records[1]["id"]]
            self.assertEqual(recorded["duration"], 1.75)
            self.assertEqual(recorded["timestamp"], "2001-01-01T23:59:58.750+00:00")
            self.assertNotIn("file_path", recorded["data"])
            self.assertEqual(unknown["duration"], 0)
            self.assertEqual(unknown["timestamp"], "2001-01-02T00:00:10.000+00:00")
