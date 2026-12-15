from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

from refresh_policy import next_refresh
from site_assets import copy_static_site


APP_ROOT = Path(__file__).resolve().parent.parent
BUILD_SCRIPT = APP_ROOT / "tools" / "build_icloud_gallery.py"
DEFAULT_OUTPUT_DIR = Path("/data/dist")
DEFAULT_CACHE_DIR = Path("/data/cache")
DEFAULT_REFRESH_INTERVAL_SECONDS = 43200
DEFAULT_PORT = 8585
DEFAULT_MAX_DOWNLOAD_BYTES = 4 * 1024 * 1024 * 1024
NGINX_CONFIG = APP_ROOT / "tools" / "nginx.conf"


def env_int(name: str, default: int) -> int:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return int(value)


def env_path(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    if not value:
        return default
    return Path(value)


def redact_album_url(value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]
    return f"sha256:{digest}"


def build_command() -> list[str]:
    output_dir = env_path("OUTPUT_DIR", DEFAULT_OUTPUT_DIR)
    cache_dir = env_path("CACHE_DIR", DEFAULT_CACHE_DIR)
    workers = env_int("WORKERS", 8)
    max_download_bytes = env_int("MAX_DOWNLOAD_BYTES", DEFAULT_MAX_DOWNLOAD_BYTES)
    max_items = os.environ.get("MAX_ITEMS", "").strip()

    command = [
        sys.executable,
        str(BUILD_SCRIPT),
        "--output-dir",
        str(output_dir),
        "--cache-dir",
        str(cache_dir),
        "--workers",
        str(workers),
        "--max-download-bytes",
        str(max_download_bytes),
    ]

    if max_items:
        command.extend(["--max-items", max_items])

    return command


def sync_static_site(output_dir: Path) -> str:
    version = copy_static_site(output_dir)
    print(f"[gallery] synced static shell version {version} into {output_dir}", flush=True)
    return version


def write_status_manifest(output_dir: Path, status: str, message: str) -> None:
    manifest_path = output_dir / "album.json"
    payload = {
        "status": status,
        "message": message,
        "albumTitle": "Shared Album",
        "generatedAt": datetime.now().astimezone().isoformat(),
        "counts": {
            "all": 0,
            "photos": 0,
            "videos": 0,
            "contributors": 0,
            "skipped": 0,
        },
        "dateRange": {
            "oldest": None,
            "newest": None,
        },
        "contributors": [],
        "skippedItems": [],
        "items": [],
    }
    temp_path = manifest_path.with_suffix(".json.part")
    temp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    temp_path.replace(manifest_path)


def read_manifest_status(output_dir: Path) -> str:
    manifest_path = output_dir / "album.json"
    if not manifest_path.exists():
        return ""
    try:
        return str(json.loads(manifest_path.read_text(encoding="utf-8")).get("status", ""))
    except (OSError, json.JSONDecodeError):
        return ""


def prepare_site_for_serving(output_dir: Path, cache_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)
    sync_static_site(output_dir)
    if not (output_dir / "album.json").exists():
        write_status_manifest(
            output_dir,
            "building",
            "The gallery is downloading media and will appear automatically when it is ready.",
        )


def stop_process(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def main() -> int:
    output_dir = env_path("OUTPUT_DIR", DEFAULT_OUTPUT_DIR).resolve()
    cache_dir = env_path("CACHE_DIR", DEFAULT_CACHE_DIR)
    port = env_int("PORT", DEFAULT_PORT)
    interval = env_int("REFRESH_INTERVAL_SECONDS", DEFAULT_REFRESH_INTERVAL_SECONDS)
    if not 1 <= port <= 65535:
        raise ValueError("Invalid PORT")
    prepare_site_for_serving(output_dir, cache_dir)

    stopping = False

    def handle_signal(_signum: int, _frame: object) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    with tempfile.TemporaryDirectory() as config_dir:
        config = Path(config_dir) / "nginx.conf"
        template = NGINX_CONFIG.read_text(encoding="utf-8")
        config.write_text(template.replace("__PORT__", str(port)), encoding="utf-8")
        server = subprocess.Popen(
            ["nginx", "-e", "stderr", "-p", f"{output_dir}/", "-c", str(config)],
            env={"PATH": os.environ["PATH"]},
        )
        builder = None
        failures = 0
        next_build = time.monotonic()
        try:
            print(f"[gallery] serving {output_dir} on port {port}", flush=True)
            while not stopping:
                if server.poll() is not None:
                    print(f"[gallery] nginx exited unexpectedly: {server.returncode}", flush=True)
                    return 1

                if builder is not None and builder.poll() is not None:
                    print(f"[gallery] build exit code: {builder.returncode}", flush=True)
                    if builder.returncode and read_manifest_status(output_dir) == "building":
                        write_status_manifest(
                            output_dir, "error", "The gallery build failed. Check the container logs for details."
                        )
                    delay, failures = next_refresh(interval, builder.returncode, failures)
                    builder = None
                    next_build = time.monotonic() + delay if delay is not None else None
                    if failures:
                        print(f"[gallery] temporary iCloud failure, retrying sync in {delay}s", flush=True)

                if builder is None and next_build is not None and time.monotonic() >= next_build:
                    album_url = os.environ.get("ALBUM_URL", "").strip()
                    if album_url:
                        print(f"[gallery] building album {redact_album_url(album_url)}", flush=True)
                        builder = subprocess.Popen(build_command(), cwd=APP_ROOT)
                    else:
                        print("[gallery] ALBUM_URL missing, serving existing archive only", flush=True)
                        if read_manifest_status(output_dir) == "building":
                            write_status_manifest(output_dir, "error", "The gallery has not been configured.")
                        next_build = None
                time.sleep(0.5)
        finally:
            if builder is not None:
                stop_process(builder)
            stop_process(server)
    return 0


if __name__ == "__main__":
    sys.exit(main())
