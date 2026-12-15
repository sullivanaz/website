from contextlib import redirect_stdout
from io import BytesIO, StringIO
import sys
from pathlib import Path
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path.cwd() / "tools"))
import build_icloud_gallery as gallery
import refresh_policy as policy


class MetadataTests(unittest.TestCase):
    def test_timeout_at_assigned_server_then_success(self):
        host = "shard.example"
        responses = [
            HTTPError("https://example.org", 330, "", {}, BytesIO(b'{"X-Apple-MMe-Host":"shard.example"}')),
            TimeoutError("private-token"),
            URLError(TimeoutError("private-token")),
            BytesIO(b'{"photos":[{}]}'),
        ]
        log = StringIO()
        with (
            patch.object(gallery, "validate_bare_public_host", return_value=host),
            patch.object(gallery, "urlopen", side_effect=responses) as fetch,
            patch.object(gallery.time, "sleep") as wait,
            redirect_stdout(log),
        ):
            self.assertEqual(gallery.fetch_album("private-token"), (host, {"photos": [{}]}))
        self.assertEqual([c.kwargs["timeout"] for c in fetch.call_args_list], [60, 60, 120, 180])
        self.assertEqual([c.args[0] for c in wait.call_args_list], [5, 20])
        self.assertNotIn("private-token", log.getvalue())

    def test_timeout_preserves_previous_archive(self):
        with (
            patch.object(sys, "argv", ["build", "--album-url", "private-token"]),
            patch.object(gallery, "urlopen", side_effect=TimeoutError) as fetch,
            patch.object(gallery.time, "sleep") as wait,
            patch.object(Path, "write_text") as write,
            patch.object(Path, "replace") as publish,
        ):
            self.assertEqual(gallery.main(), policy.TEMPORARY_FAILURE)
            self.assertEqual(fetch.call_count, 3)
            self.assertEqual(wait.call_count, 2)
            write.assert_not_called()
            publish.assert_not_called()

    def test_unrelated_error_is_not_retried(self):
        with patch.object(gallery, "urlopen", side_effect=URLError("invalid URL")) as fetch:
            with self.assertRaises(URLError):
                gallery.fetch_album("example")
            self.assertEqual(fetch.call_count, 1)

    def test_gateway_timeout_then_success(self):
        error = HTTPError("https://example.org", 504, "timeout", {}, BytesIO(b"not JSON"))
        with (
            patch.object(gallery, "urlopen", side_effect=[error, BytesIO(b'{"items":{}}')]),
            patch.object(gallery.time, "sleep") as wait,
        ):
            self.assertEqual(gallery.post_json("https://example.org", {}), {"items": {}})
            wait.assert_called_once_with(5)

    def test_refresh_delay_resets_after_success(self):
        failures = 0
        for delay in (300, 900, 3600, 3600):
            seconds, failures = policy.next_refresh(43200, policy.TEMPORARY_FAILURE, failures)
            self.assertEqual(seconds, delay)
        self.assertEqual(policy.next_refresh(43200, 0, failures), (43200, 0))
        self.assertEqual(policy.next_refresh(43200, 1, failures), (43200, 0))
        self.assertEqual(policy.next_refresh(60, policy.TEMPORARY_FAILURE, 0), (60, 1))
        self.assertEqual(policy.next_refresh(0, policy.TEMPORARY_FAILURE, 0), (None, 0))
