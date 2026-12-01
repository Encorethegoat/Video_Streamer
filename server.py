import json
import os
import shutil
import subprocess
import tkinter as tk
from tkinter import filedialog
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

CHUNK_SIZE = 256 * 1024  # 256 KB per packet
current_video_path: str | None = None
current_meta: dict = {}


def is_local_host(request: Request) -> bool:
    host_header = (request.headers.get("host") or "").lower()
    forwarded = request.headers.get("x-forwarded-for") or request.headers.get("cf-connecting-ip")
    client_ip = request.client.host if request.client else ""
    is_local_ip = client_ip in ("127.0.0.1", "::1", "localhost")
    is_local_header = host_header.startswith("localhost") or host_header.startswith("127.0.0.1")
    return is_local_ip and is_local_header and not forwarded


def open_file_dialog() -> str | None:
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    root.update()
    file_path = filedialog.askopenfilename(
        title="Select ANY Video to Stream",
        filetypes=[
            ("Video Files", "*.mp4 *.mkv *.mov *.avi *.webm *.flv *.wmv *.m4v"),
            ("All Files", "*.*"),
        ],
    )
    root.destroy()
    return file_path if file_path else None


def probe_video(file_path: str) -> dict:
    """Inspect codecs and duration so we only transcode what Chrome can't play."""
    meta = {
        "video_codec": None,
        "pix_fmt": None,
        "audio_codec": None,
        "has_audio": False,
        "duration": 0.0,
        "copy_video": False,
        "copy_audio": False,
        "mode": "LIVE TRANSCODE",
        "mime_codec": 'video/mp4; codecs="avc1.640028, mp4a.40.2"',
    }

    if not shutil.which("ffprobe"):
        return meta

    try:
        cmd = [
            "ffprobe",
            "-v", "quiet",
            "-print_format", "json",
            "-show_streams",
            "-show_format",
            file_path,
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        data = json.loads(result.stdout)

        for stream in data.get("streams", []):
            stype = stream.get("codec_type")
            if stype == "video" and not meta["video_codec"]:
                meta["video_codec"] = stream.get("codec_name")
                meta["pix_fmt"] = stream.get("pix_fmt")
            elif stype == "audio" and not meta["audio_codec"]:
                meta["audio_codec"] = stream.get("codec_name")
                meta["has_audio"] = True

        duration = data.get("format", {}).get("duration")
        if duration:
            meta["duration"] = float(duration)

        # Chrome MSE plays 8-bit H.264 and AAC natively without re-encoding
        meta["copy_video"] = (
            meta["video_codec"] == "h264"
            and meta["pix_fmt"] in ("yuv420p", "yuvj420p")
        )
        meta["copy_audio"] = meta["audio_codec"] == "aac"

        if meta["copy_video"] and (not meta["has_audio"] or meta["copy_audio"]):
            meta["mode"] = "FAST COPY (0% CPU)"
        elif meta["copy_video"]:
            meta["mode"] = "FAST VIDEO + AUDIO CONVERT"
        else:
            meta["mode"] = "LIVE TRANSCODE"

        meta["mime_codec"] = (
            'video/mp4; codecs="avc1.640028, mp4a.40.2"'
            if meta["has_audio"]
            else 'video/mp4; codecs="avc1.640028"'
        )
    except Exception as e:
        print(f"ffprobe warning: {e}")

    return meta


def set_video(file_path: str):
    global current_video_path, current_meta
    current_video_path = file_path
    current_meta = probe_video(file_path)
    print(f"Selected: {file_path} | Mode: {current_meta['mode']}")


@app.get("/")
def serve_player():
    return FileResponse("index.html")


@app.get("/info")
def video_info(request: Request):
    ready = bool(current_video_path and os.path.exists(current_video_path))
    base_name = os.path.splitext(os.path.basename(current_video_path))[0] + ".mp4" if ready else None
    return {
        "ready": ready,
        "filename": base_name,
        "original_name": os.path.basename(current_video_path) if ready else None,
        "size": os.path.getsize(current_video_path) if ready else 0,
        "duration": current_meta.get("duration", 0.0) if ready else 0.0,
        "mode": current_meta.get("mode", "") if ready else "",
        "mime_codec": current_meta.get("mime_codec", 'video/mp4; codecs="avc1.640028, mp4a.40.2"'),
        "is_host": is_local_host(request),
    }


@app.post("/select-file")
def select_file(request: Request):
    if not is_local_host(request):
        raise HTTPException(status_code=403, detail="Only the host can select files.")

    chosen = open_file_dialog()
    if chosen and os.path.exists(chosen):
        set_video(chosen)

    return video_info(request)


@app.get("/stream")
def stream_video():
    if not current_video_path or not os.path.exists(current_video_path):
        raise HTTPException(status_code=404, detail="No video selected on host.")

    if not shutil.which("ffmpeg"):
        raise HTTPException(
            status_code=500,
            detail="FFmpeg not found on host. Run: winget install --id Gyan.FFmpeg",
        )

    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel", "error",
        "-i", current_video_path,
        "-map", "0:v:0",
        "-map", "0:a:0?",
    ]

    if current_meta.get("copy_video"):
        cmd += ["-c:v", "copy"]
    else:
        cmd += [
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-tune", "zerolatency",
            "-crf", "23",
            "-pix_fmt", "yuv420p",
        ]

    if current_meta.get("has_audio"):
        if current_meta.get("copy_audio"):
            cmd += ["-c:a", "copy"]
        else:
            cmd += ["-c:a", "aac", "-b:a", "192k", "-ac", "2"]
    else:
        cmd += ["-an"]

    cmd += [
        "-f", "mp4",
        "-movflags", "frag_keyframe+empty_moov+default_base_moof",
        "pipe:1",
    ]

    def ffmpeg_stream():
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=CHUNK_SIZE,
        )
        try:
            while True:
                chunk = proc.stdout.read(CHUNK_SIZE)
                if not chunk:
                    break
                yield chunk
        finally:
            if proc.poll() is None:
                proc.kill()
            if proc.stdout:
                proc.stdout.close()
            proc.wait()

    headers = {
        "Content-Type": "video/mp4",
        "Cache-Control": "no-store",
    }
    return StreamingResponse(ffmpeg_stream(), headers=headers)


if __name__ == "__main__":
    import uvicorn

    if not shutil.which("ffmpeg"):
        print("WARNING: ffmpeg is not in PATH. Install it with: winget install --id Gyan.FFmpeg")

    print("Opening file picker to select a video...")
    chosen = open_file_dialog()
    if chosen and os.path.exists(chosen):
        set_video(chosen)
    else:
        print("No video selected yet. Open http://localhost:8000 to pick one.")

    uvicorn.run(app, host="0.0.0.0", port=8000)