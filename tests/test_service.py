"""Offline integration checks for the Linux container. No real album or data volume."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from http.client import HTTPConnection
from pathlib import Path


@unittest.skipUnless(sys.platform == "linux" and shutil.which("nginx"), "requires Linux and nginx")
class ServiceTests(unittest.TestCase):
    def request(self, path, headers=None):
        conn = HTTPConnection("127.0.0.1", 18765, timeout=3)
        try:
            conn.request("GET", path, headers=headers or {})
            response = conn.getresponse()
            return response.status, response.headers, response.read()
        finally:
            conn.close()

    def test_offline_archive(self):
        self.assertNotEqual(os.getuid(), 0)
        with tempfile.TemporaryDirectory() as folder:
            dist = Path(folder) / "published"
            videos = dist / "assets/videos"
            videos.mkdir(parents=True)
            (videos / "2025-01-01-test.mp4").write_bytes(b"0123456789")
            (videos / "unfinished.mp4.part").write_bytes(b"pending")
            (dist / "album.json.part").write_text("pending")
            (dist / "private.txt").write_text("not published")
            (videos / "link.mp4").symlink_to(dist / "private.txt")
            thumbs = dist / "assets/thumbs"
            thumbs.mkdir()
            (thumbs / "test.webp").write_bytes(b"image")
            archived = {"albumTitle": "Archive", "items": [{"archived": True}]}
            (dist / "album.json").write_text(json.dumps(archived))
            env = dict(os.environ, PORT="18765", OUTPUT_DIR=str(dist), CACHE_DIR=folder + "/cache",
                       ALBUM_URL=";", REFRESH_INTERVAL_SECONDS="0")
            # A deliberately empty token makes the refresh exit before any network access.
            log = Path(folder) / "service.log"
            with log.open("wb") as stream:
                proc = subprocess.Popen(
                    [sys.executable, "tools/run_gallery_service.py"], env=env,
                    stdout=stream, stderr=subprocess.STDOUT,
                )
            try:
                for _ in range(80):
                    self.assertIsNone(proc.poll(), log.read_text())
                    try:
                        status, headers, body = self.request("/")
                        break
                    except ConnectionError:
                        time.sleep(0.1)
                else:
                    self.fail(log.read_text())
                self.assertEqual(status, 200)
                self.assertIn(b"Shared Album", body)
                self.assertEqual(headers["Cache-Control"], "no-store")
                self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
                for path in ("/app.js?v=1", "/styles.css?v=1"):
                    self.assertIn("immutable", self.request(path)[1]["Cache-Control"])
                self.assertEqual(self.request("/assets/thumbs/test.webp")[1]["Content-Type"], "image/webp")
                status, headers, body = self.request("/assets/videos/2025-01-01-test.mp4", {"Range": "bytes=3-5"})
                self.assertEqual((status, headers["Content-Type"], body), (206, "video/mp4", b"345"))
                for path in ("/private.txt", "/album.json.part", "/assets/videos/",
                             "/assets/videos/unfinished.mp4.part", "/assets/videos/link.mp4"):
                    self.assertEqual(self.request(path)[0], 404, path)
                for _ in range(80):
                    if "[gallery] build exit code: 1" in log.read_text():
                        break
                    time.sleep(0.1)
                else:
                    self.fail(log.read_text())
                status, headers, body = self.request("/album.json")
                self.assertEqual((status, headers["Cache-Control"], json.loads(body)), (200, "no-store", archived))
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                    self.fail("service did not shut down cleanly")
            self.assertEqual(proc.returncode, 0)


if __name__ == "__main__":
    unittest.main()
