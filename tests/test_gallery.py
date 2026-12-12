import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path.cwd() / "tools"))
import build_icloud_gallery as gallery
import run_gallery_service as service


class GalleryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dist = Path(temp.name) / "dist"
        self.cache = Path(temp.name) / "cache"
        service.prepare_site_for_serving(self.dist, self.cache)
        self.manifest = self.dist / "album.json"

    def test_album_url_stays_out_of_service_command(self):
        with patch.dict(os.environ, {"ALBUM_URL": "example-token"}):
            command = service.build_command()
            self.assertNotIn("example-token", command)
            with patch.object(sys, "argv", command[1:]):
                self.assertEqual(gallery.parse_args().album_url, "example-token")
            with patch.object(sys, "argv", ["build", "--album-url", "override"]):
                self.assertEqual(gallery.parse_args().album_url, "override")

    def test_refresh_preserves_old_photos_and_videos(self):
        stem = "2025-01-01-sample"
        for folder in ("images", "thumbs", "posters", "videos"):
            (self.dist / "assets" / folder).mkdir(parents=True)
        for folder in ("images", "thumbs"):
            Image.new("RGB", (4, 4)).save(self.dist / "assets" / folder / f"{stem}.webp")
        video = "2025-02-01-movie"
        for folder in ("posters", "thumbs"):
            Image.new("RGB", (4, 4)).save(self.dist / "assets" / folder / f"{video}.webp")
        (self.dist / "assets/videos" / f"{video}.mp4").write_bytes(b"sample")
        old = gallery.discover_archived_asset_items(self.dist)
        self.assertEqual(len(old), 2)
        old[0].update(id="original", caption="Original caption")
        self.manifest.write_text(json.dumps({"items": old[:1]}))
        self.refresh()
        items = json.loads(self.manifest.read_text())["items"]
        self.assertEqual(len(items), 3)
        self.assertEqual(items[-1]["caption"], "Original caption")
        self.assertTrue(all(item["archived"] for item in items[1:]))
        self.assertEqual(len(gallery.merge_preserved_items(self.dist, items[:1])), 3)

    def refresh(self):
        argv = ["build", "--album-url", "test", "--output-dir", str(self.dist),
                "--cache-dir", str(self.cache)]
        item = {"id": "new", "type": "photo", "dateCreated": "2026-01-01T00:00:00Z",
                "contributor": "Test", "src": "assets/images/new.webp"}
        with (
            patch.object(sys, "argv", argv),
            patch.object(gallery, "fetch_album", return_value=("example", {"photos": [item]})),
            patch.object(gallery, "build_asset_url_map", return_value={}),
            patch.object(gallery, "process_item", return_value=item),
        ):
            self.assertEqual(gallery.main(), 0)

    def test_interrupted_manifest_write_leaves_archive_intact(self):
        previous = b'{"items": [], "albumTitle": "Saved"}'
        self.manifest.write_bytes(previous)
        original = Path.replace

        def interrupt(path, destination):
            if destination == self.manifest:
                raise OSError("interrupted publish")
            return original(path, destination)

        with patch.object(Path, "replace", interrupt), self.assertRaisesRegex(OSError, "interrupted"):
            self.refresh()
        self.assertEqual(self.manifest.read_bytes(), previous)
