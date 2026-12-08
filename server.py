"""Run the TikTok Archive interface and its local download worker."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
ARCHIVES = ROOT / "archives"
PORT = int(os.environ.get("PORT", "8765"))
ORIGINS = {f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"}
ORIGINS.update(value.strip().rstrip("/") for value in
               os.environ.get("PAGES_ORIGIN", "").split(",") if value.strip())
HANDLE = r"[A-Za-z0-9_.]{1,24}"
PROFILE = re.compile(rf"https?://(?:www\.|m\.)?tiktok\.com/@({HANDLE})/?", re.I)
JOB_PATH = re.compile(r"/api/jobs/([a-f0-9]{32})(/archive)?")
JOBS = {}
LOCK = threading.Lock()


def profile_url(value):
    value = value.strip()
    match = PROFILE.fullmatch(re.split(r"[?#]", value, maxsplit=1)[0])
    handle = match.group(1) if match else value.removeprefix("@")
    if not re.fullmatch(HANDLE, handle) or handle.endswith("."):
        raise ValueError("Enter a TikTok account URL or @handle.")
    return f"https://www.tiktok.com/@{handle.lower()}"


def job_format(hd_only):
    mp4 = "best[ext=mp4][format_note!~=?watermark]"
    return mp4 + "[width>=720][height>=720]" if hd_only else mp4


def run_job(job_id, url, hd_only):
    folder = ARCHIVES / job_id
    scratch = folder / "videos"
    archive = folder / "videos.zip"
    found = set()
    saved = set()
    below_hd = set()
    unknown_quality = set()
    format_errors = set()
    errors = 0

    def update(**values):
        with LOCK:
            JOBS[job_id].update(values)
            snapshot = JOBS[job_id].copy()
        temporary = folder / "status.tmp"
        temporary.write_text(json.dumps(snapshot), encoding="utf-8")
        temporary.replace(folder / "status.json")

    try:
        scratch.mkdir(parents=True)
        update()
        with (folder / "download.log").open("w", encoding="utf-8") as log:
            with subprocess.Popen([
                "yt-dlp", "--ignore-config", "--ignore-errors", "--yes-playlist",
                "--no-progress", "--no-colors", "--newline", "--socket-timeout", "20",
                "--retries", "2", "--extractor-retries", "2", "--sleep-interval", "1",
                "--format", job_format(hd_only), "--format-sort-force",
                "--format-sort", "res,br,fps",
                "--output", str(scratch / "%(id)s.%(ext)s"),
                "--print", "pre_process:FOUND %(id)s",
                "--print", "after_move:ARCHIVED %(id)s %(width)s %(height)s",
                "--no-simulate", "--", url,
            ], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                encoding="utf-8", errors="replace", bufsize=1) as process:
                for line in process.stdout:
                    log.write(line)
                    log.flush()
                    if match := re.fullmatch(r"FOUND (\d+)\s*", line):
                        found.add(match[1])
                        update(found=len(found))
                    elif match := re.fullmatch(r"ARCHIVED (\d+) (\d+|NA) (\d+|NA)\s*", line):
                        saved.add(match[1])
                        found.add(match[1])
                        if "NA" in match.groups()[1:]:
                            unknown_quality.add(match[1])
                        elif min(int(match[2]), int(match[3])) < 720:
                            below_hd.add(match[1])
                        update(downloaded=len(saved), found=len(found), phase="downloading",
                               belowHd=len(below_hd), unknownQuality=len(unknown_quality))
                    elif line.startswith("ERROR:"):
                        errors += 1
                        if match := re.search(r"\[TikTok\] (\d+):", line):
                            found.add(match[1])
                            if "Requested format is not available" in line:
                                format_errors.add(match[1])
                        update(errors=errors, found=len(found), formatErrors=len(format_errors))
                    elif line.startswith("WARNING:") and "same page" in line:
                        update(incomplete=True)
                if process.wait() != 0 and not errors:
                    errors += 1

        videos = sorted(p for p in scratch.glob("*.mp4") if p.stem.isdigit())
        if not videos:
            update(phase="failed", errors=errors, message=(
                "No matching videos were found. The account may be unavailable, "
                "TikTok may be blocking access, or the videos may not meet the selected quality."
            ))
            return
        update(phase="packing", downloaded=len(videos), errors=errors)
        pending_archive = archive.with_suffix(".tmp")
        with zipfile.ZipFile(pending_archive, "w", compression=zipfile.ZIP_STORED) as output:
            for video in videos:
                output.write(video, video.name)
        pending_archive.replace(archive)
        update(phase="ready")
    except (OSError, ValueError, zipfile.LargeZipFile) as error:
        with LOCK:
            JOBS[job_id].update(phase="failed", message=f"Could not create the archive. {error}")
    else:
        if archive.is_file():
            shutil.rmtree(scratch, ignore_errors=True)


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, payload=None):
        body = json.dumps(payload).encode() if payload is not None else b""
        self.send_response(status)
        origin = self.headers.get("Origin")
        if origin in ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_OPTIONS(self):
        self.reply(204 if self.headers.get("Origin") in ORIGINS else 403)

    def do_POST(self):
        if self.path != "/api/jobs":
            return self.reply(404, {"message": "Route unavailable."})
        if self.headers.get("Origin") not in ORIGINS:
            return self.reply(403, {"message": "This interface is outside the configured origins."})
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 4096 or self.headers.get_content_type() != "application/json":
                raise ValueError
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict) or not isinstance(data.get("profile"), str):
                raise ValueError
            url = profile_url(data["profile"])
        except (ValueError, UnicodeError):
            return self.reply(400, {"message": "Enter a valid TikTok account URL or @handle."})
        if not shutil.which("yt-dlp"):
            return self.reply(503, {"message": "Install yt-dlp and restart the companion."})
        with LOCK:
            busy = any(job["phase"] in {"scanning", "downloading", "packing"} for job in JOBS.values())
            if not busy:
                job_id = uuid.uuid4().hex
                JOBS[job_id] = dict(phase="scanning", downloaded=0, found=0, errors=0, incomplete=False,
                                    belowHd=0, unknownQuality=0, formatErrors=0,
                                    handle=url.split("/@")[-1])
        if busy:
            return self.reply(409, {"message": "An archive is already running. Wait for it to finish."})
        threading.Thread(target=run_job, args=(job_id, url, data.get("hdOnly") is True),
                         daemon=True).start()
        self.reply(202, {"id": job_id})

    def do_GET(self):
        route = urlsplit(self.path).path
        if match := JOB_PATH.fullmatch(route):
            job_id, download = match.groups()
            with LOCK:
                job = JOBS.get(job_id, {}).copy()
            if not job:
                try:
                    job = json.loads((ARCHIVES / job_id / "status.json").read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    return self.reply(404, {"message": "This job is no longer available."})
                if job["phase"] in {"scanning", "downloading", "packing"}:
                    job.update(phase="failed", message=(
                        "This download was interrupted. Start a new archive to try again."
                    ))
            if not download:
                return self.reply(200, job)
            if job["phase"] != "ready":
                return self.reply(409, {"message": "The archive is still being prepared."})
            return self.send_file(ARCHIVES / job_id / "videos.zip", "application/zip",
                                  f'{job["handle"]}-tiktok.zip')
        if route == "/api/health":
            return self.reply(200, {"extractor": bool(shutil.which("yt-dlp"))})
        if route == "/":
            return self.send_file(ROOT / "docs" / "index.html", "text/html; charset=utf-8")
        self.reply(404, {"message": "Route unavailable."})

    def send_file(self, path, content_type, filename=None):
        try:
            source = path.open("rb")
        except OSError:
            return self.reply(404, {"message": "File unavailable."})
        with source:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(os.fstat(source.fileno()).st_size))
            self.send_header("Cache-Control", "no-store")
            if filename:
                self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.end_headers()
            try:
                shutil.copyfileobj(source, self.wfile)
            except (BrokenPipeError, ConnectionResetError):
                pass


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", PORT), Handler) as server:
        print(f"TikTok Archive running at http://127.0.0.1:{PORT}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
