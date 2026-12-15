
from flask import Flask, render_template, request, jsonify, send_file
from pathlib import Path
from urllib.parse import urlparse
from datetime import datetime
import yt_dlp
import threading
import uuid
import shutil
import sqlite3

app = Flask(__name__)

# CONFIGURATION
BASE_DIR = Path(__file__).resolve().parent
DOWNLOAD_FOLDER = BASE_DIR / "downloads"
DOWNLOAD_FOLDER.mkdir(parents=True, exist_ok=True)

COOKIES_FILE = BASE_DIR / "cookies.txt"
FFMPEG_PATH = (
    r"D:\ffmpeg-9.1-essentials_build"
    r"\ffmpeg-9.1-essentials_build\bin"
)
DATABASE = BASE_DIR / "downly_history.db"

JOBS = {}
JOBS_LOCK = threading.Lock()

# DATABASE
def get_db():
    connection = sqlite3.connect(DATABASE, timeout=30)
    connection.row_factory = sqlite3.Row
    return connection

def initialize_database():
    with get_db() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS downloads (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                filename TEXT NOT NULL,
                file_path TEXT NOT NULL,
                media_format TEXT NOT NULL,
                quality TEXT,
                channel TEXT,
                thumbnail TEXT,
                video_url TEXT NOT NULL,
                file_size INTEGER DEFAULT 0,
                created_at TEXT NOT NULL
            )
        """)
        db.commit()

initialize_database()

# URL VALIDATION
def validate_youtube_url(url):
    try:
        parsed = urlparse(url.strip())
        allowed_hosts = {
            "youtube.com", "www.youtube.com", "m.youtube.com",
            "music.youtube.com", "youtu.be", "www.youtu.be"
        }
        return (
            parsed.scheme in {"https", "http"}
            and parsed.hostname in allowed_hosts
        )
    except Exception:
        return False

# JOB HELPERS
def get_job(job_id):
    with JOBS_LOCK:
        return JOBS.get(job_id)

def update_job(job_id, **kwargs):
    with JOBS_LOCK:
        if job_id in JOBS:
            JOBS[job_id].update(kwargs)

def safe_file_in_downloads(path):
    resolved = Path(path).resolve()
    try:
        resolved.relative_to(DOWNLOAD_FOLDER.resolve())
        return resolved
    except ValueError:
        return None

# HISTORY
def save_history(info, file_path, url, media_format, quality):
    history_id = uuid.uuid4().hex
    file_size = file_path.stat().st_size
    title = info.get("title") or file_path.stem
    channel = info.get("channel") or "Unknown creator"
    thumbnail = info.get("thumbnail")
    created_at = datetime.now().astimezone().isoformat(
        timespec="seconds"
    )

    with get_db() as db:
        db.execute("""
            INSERT INTO downloads (
                id, title, filename, file_path, media_format,
                quality, channel, thumbnail, video_url,
                file_size, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            history_id, title, file_path.name,
            str(file_path.resolve()), media_format, quality,
            channel, thumbnail, url, file_size, created_at
        ))
        db.commit()

    return history_id

def get_history_item(history_id):
    with get_db() as db:
        return db.execute(
            "SELECT * FROM downloads WHERE id = ?",
            (history_id,)
        ).fetchone()

# PROGRESS TRACKING
def progress_hook(job_id):
    def hook(data):
        job = get_job(job_id)

        if not job:
            raise yt_dlp.utils.DownloadError(
                "Download job not found."
            )

        if job["cancel_event"].is_set():
            raise yt_dlp.utils.DownloadError(
                "Download cancelled."
            )

        if data.get("status") == "downloading":
            downloaded = data.get("downloaded_bytes", 0) or 0
            total = (
                data.get("total_bytes")
                or data.get("total_bytes_estimate")
                or 0
            )

            percent = downloaded / total * 100 if total else 0

            update_job(
                job_id,
                status="downloading",
                percent=round(percent, 1),
                downloaded=downloaded,
                total=total,
                speed=data.get("speed") or 0,
                eta=data.get("eta")
            )

        elif data.get("status") == "finished":
            update_job(
                job_id,
                status="processing",
                percent=100
            )

    return hook

# COMMON YT-DLP OPTIONS
def get_base_options(job_id=None):
    options = {
        "ffmpeg_location": FFMPEG_PATH,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "windowsfilenames": True,
        "continuedl": True
    }

    if COOKIES_FILE.is_file():
        options["cookiefile"] = str(COOKIES_FILE)

    if job_id:
        options["progress_hooks"] = [
            progress_hook(job_id)
        ]

    return options

# DOWNLOAD WORKER
def download_worker(job_id, url, media_format, quality):
    work_dir = DOWNLOAD_FOLDER / job_id
    work_dir.mkdir(parents=True, exist_ok=True)

    update_job(job_id, work_dir=str(work_dir))

    if media_format == "mp3":
        format_selector = "bestaudio/best"
    elif quality == "best":
        format_selector = "bv*+ba/b"
    else:
        format_selector = (
            f"bv*[height<={quality}]+ba/"
            f"b[height<={quality}]/b"
        )

    options = get_base_options(job_id)

    options.update({
        "format": format_selector,
        "outtmpl": str(work_dir / "%(title)s.%(ext)s"),
        "merge_output_format": "mp4"
    })

    if media_format == "mp3":
        options["postprocessors"] = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192"
        }]

    try:
        update_job(job_id, status="starting")

        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)

        file_path = Path(filename)

        file_path = file_path.with_suffix(
            ".mp3" if media_format == "mp3" else ".mp4"
        )

        if not file_path.exists():
            extension = (
                "*.mp3" if media_format == "mp3" else "*.mp4"
            )
            candidates = list(work_dir.glob(extension))

            if not candidates:
                raise FileNotFoundError(
                    "Downloaded file could not be found. "
                    "Check FFmpeg."
                )

            file_path = candidates[0]

        job = get_job(job_id)

        if job and job["cancel_event"].is_set():
            update_job(job_id, status="cancelled")
            shutil.rmtree(work_dir, ignore_errors=True)
            return

        history_id = save_history(
            info, file_path, url, media_format, quality
        )

        update_job(
            job_id,
            status="completed",
            percent=100,
            file_path=str(file_path),
            filename=file_path.name,
            history_id=history_id
        )

    except Exception as error:
        job = get_job(job_id)

        if job and job["cancel_event"].is_set():
            update_job(job_id, status="cancelled")
            shutil.rmtree(work_dir, ignore_errors=True)
        else:
            update_job(
                job_id,
                status="error",
                error=str(error)
            )

# HOME PAGE
@app.route("/")
def home():
    return render_template("index.html")

# VIDEO PREVIEW
@app.route("/preview", methods=["POST"])
def preview():
    data = request.get_json(silent=True) or {}
    url = str(data.get("url", "")).strip()

    if not validate_youtube_url(url):
        return jsonify({
            "error": "Please enter a valid YouTube URL."
        }), 400

    try:
        options = get_base_options()
        options["skip_download"] = True

        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=False)

        return jsonify({
            "title": info.get("title"),
            "thumbnail": info.get("thumbnail"),
            "duration": info.get("duration"),
            "channel": info.get("channel")
        })

    except Exception as error:
        return jsonify({"error": str(error)}), 400

# START DOWNLOAD
@app.route("/download", methods=["POST"])
def start_download():
    data = request.get_json(silent=True) or {}

    url = str(data.get("url", "")).strip()
    media_format = str(data.get("format", "mp4")).lower()
    quality = str(data.get("quality", "best"))

    if not validate_youtube_url(url):
        return jsonify({"error": "Invalid YouTube URL."}), 400

    if media_format not in {"mp4", "mp3"}:
        return jsonify({"error": "Invalid format."}), 400

    if quality not in {"best", "1080", "720", "480", "360"}:
        return jsonify({"error": "Invalid quality."}), 400

    job_id = uuid.uuid4().hex

    with JOBS_LOCK:
        JOBS[job_id] = {
            "status": "queued",
            "percent": 0,
            "speed": 0,
            "eta": None,
            "downloaded": 0,
            "total": 0,
            "error": None,
            "file_path": None,
            "filename": None,
            "history_id": None,
            "cancel_event": threading.Event(),
            "work_dir": None
        }

    thread = threading.Thread(
        target=download_worker,
        args=(job_id, url, media_format, quality),
        daemon=True
    )
    thread.start()

    return jsonify({"job_id": job_id})

# DOWNLOAD PROGRESS
@app.route("/progress/<job_id>")
def download_progress(job_id):
    job = get_job(job_id)

    if not job:
        return jsonify({"error": "Job not found."}), 404

    return jsonify({
        "status": job["status"],
        "percent": job["percent"],
        "speed": job["speed"],
        "eta": job["eta"],
        "downloaded": job["downloaded"],
        "total": job["total"],
        "error": job["error"],
        "history_id": job["history_id"]
    })

# CANCEL DOWNLOAD
@app.route("/cancel/<job_id>", methods=["POST"])
def cancel_download(job_id):
    job = get_job(job_id)

    if not job:
        return jsonify({"error": "Job not found."}), 404

    if job["status"] in {"completed", "error", "cancelled"}:
        return jsonify({
            "error": "Job has already finished."
        }), 409

    job["cancel_event"].set()

    return jsonify({"message": "Cancellation requested."})

# DOWNLOAD COMPLETED FILE
@app.route("/file/<job_id>")
def download_file(job_id):
    job = get_job(job_id)

    if not job or job["status"] != "completed":
        return jsonify({"error": "File is not ready."}), 404

    file_path = safe_file_in_downloads(job["file_path"])

    if not file_path or not file_path.is_file():
        return jsonify({"error": "File no longer exists."}), 404

    return send_file(
        file_path,
        as_attachment=True,
        download_name=job["filename"]
    )

# DOWNLOAD HISTORY API
@app.route("/history")
def download_history():
    with get_db() as db:
        rows = db.execute("""
            SELECT * FROM downloads
            ORDER BY created_at DESC
        """).fetchall()

    history = []

    for row in rows:
        file_path = Path(row["file_path"])

        history.append({
            "id": row["id"],
            "title": row["title"],
            "filename": row["filename"],
            "format": row["media_format"].upper(),
            "quality": row["quality"],
            "channel": row["channel"],
            "thumbnail": row["thumbnail"],
            "file_size": row["file_size"],
            "created_at": row["created_at"],
            "available": file_path.is_file(),
            "download_url": (
                f"/history/{row['id']}/download"
            )
        })

    return jsonify({"history": history})

# DOWNLOAD AGAIN FROM HISTORY
@app.route("/history/<history_id>/download")
def download_from_history(history_id):
    row = get_history_item(history_id)

    if not row:
        return jsonify({
            "error": "History entry not found."
        }), 404

    file_path = safe_file_in_downloads(row["file_path"])

    if not file_path:
        return jsonify({"error": "Invalid file location."}), 403

    if not file_path.is_file():
        return jsonify({
            "error": "Saved file no longer exists."
        }), 404

    return send_file(
        file_path,
        as_attachment=True,
        download_name=row["filename"]
    )

# DELETE HISTORY ENTRY AND FILE
@app.route(
    "/history/<history_id>",
    methods=["DELETE"]
)
def delete_history(history_id):
    row = get_history_item(history_id)

    if not row:
        return jsonify({
            "error": "History entry not found."
        }), 404

    file_path = safe_file_in_downloads(row["file_path"])

    if not file_path:
        return jsonify({"error": "Invalid file location."}), 403

    with get_db() as db:
        db.execute(
            "DELETE FROM downloads WHERE id = ?",
            (history_id,)
        )
        db.commit()

    if file_path.is_file():
        file_path.unlink()

    if file_path.parent.parent == DOWNLOAD_FOLDER.resolve():
        shutil.rmtree(file_path.parent, ignore_errors=True)

    return jsonify({"message": "History entry deleted."})

# DASHBOARD STATISTICS
@app.route("/stats")
def dashboard_stats():
    with get_db() as db:
        total = db.execute(
            "SELECT COUNT(*) AS total FROM downloads"
        ).fetchone()["total"]

        storage = db.execute(
            "SELECT COALESCE(SUM(file_size), 0) AS storage "
            "FROM downloads"
        ).fetchone()["storage"]

        formats = db.execute("""
            SELECT
                SUM(CASE WHEN UPPER(media_format) = 'MP4'
                    THEN 1 ELSE 0 END) AS mp4,
                SUM(CASE WHEN UPPER(media_format) = 'MP3'
                    THEN 1 ELSE 0 END) AS mp3
            FROM downloads
        """).fetchone()

    return jsonify({
        "total_downloads": total,
        "storage_used": storage,
        "mp4_downloads": formats["mp4"] or 0,
        "mp3_downloads": formats["mp3"] or 0
    })

# RUN SERVER
if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=5000,
        debug=False,
        threaded=True
    )