import subprocess
import socket
import sys
import time
from pathlib import Path

PREPARED_DIR = Path.home() / "Downloads" / "prepared_clips"
LOG_DIR = PREPARED_DIR / "logs"

MEDIAMTX_BIN = Path.home() / "LT_Work" / "mediamtx"
MEDIAMTX_CONFIG = Path.home() / "LT_Work" / "mediamtx.yml"

START_STREAM = 10
END_STREAM = 49
TOTAL_STREAMS = END_STREAM - START_STREAM + 1

RTSP_HOST = "127.0.0.1"
RTSP_PORT = 8554

VIDEO_EXTENSIONS = {
    ".mp4", ".mkv", ".avi", ".mov", ".m4v", ".webm"
}

processes = []
log_files = []
mediamtx_process = None
mediamtx_log = None


def port_is_open():
    try:
        with socket.create_connection(
            (RTSP_HOST, RTSP_PORT), timeout=1
        ):
            return True
    except OSError:
        return False


def start_mediamtx():
    global mediamtx_process, mediamtx_log

    print("\n[MEDIAMTX] Checking RTSP server...")

    if port_is_open():
        print("[MEDIAMTX] Already running.")
        return

    if not MEDIAMTX_BIN.is_file():
        raise RuntimeError(
            f"MediaMTX executable not found: {MEDIAMTX_BIN}"
        )

    if not MEDIAMTX_BIN.stat().st_mode & 0o111:
        raise RuntimeError(
            f"MediaMTX is not executable: {MEDIAMTX_BIN}\n"
            f"Run: chmod +x {MEDIAMTX_BIN}"
        )

    print(f"[MEDIAMTX] Starting: {MEDIAMTX_BIN}")

    mediamtx_log = open(LOG_DIR / "mediamtx.log", "a")

    mediamtx_process = subprocess.Popen(
	[str(MEDIAMTX_BIN), str(MEDIAMTX_CONFIG)],
        stdout=mediamtx_log,
        stderr=subprocess.STDOUT,
        start_new_session=True
    )

    for _ in range(30):
        if port_is_open():
            print("[MEDIAMTX] Started successfully.")
            return

        if mediamtx_process.poll() is not None:
            raise RuntimeError(
                "MediaMTX exited. Check clips/logs/mediamtx.log"
            )

        time.sleep(1)

    raise RuntimeError(
        "MediaMTX did not open port 8554. "
        "Check clips/logs/mediamtx.log"
    )


def discover_videos():
    videos = []

    folders = sorted(
        p for p in PREPARED_DIR.iterdir()
        if p.is_dir()
    )

    for folder in folders:
        folder_videos = sorted(
            p for p in folder.iterdir()
            if p.is_file() and p.suffix.lower() == ".mp4"
        )

        print(f"{folder.name}: {len(folder_videos)} videos")
        videos.extend(folder_videos)

    if len(videos) < TOTAL_STREAMS:
        raise RuntimeError(
            f"Found {len(videos)} prepared videos; "
            f"need {TOTAL_STREAMS}."
        )

    return videos[:TOTAL_STREAMS]
def start_stream(video, stream_number):

    stream_name = f"live{stream_number}"

    rtsp_url = (
        f"rtsp://{RTSP_HOST}:{RTSP_PORT}/{stream_name}"
    )

    log_path = LOG_DIR / f"{stream_name}.log"
    log_file = open(log_path, "w")

    command = [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-loglevel", "warning",

        "-re",
        "-stream_loop", "-1",
        "-i", str(video),

        "-c:v", "copy",
        "-an",

        "-f", "rtsp",
        "-rtsp_transport", "tcp",

        rtsp_url
    ]

    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=log_file
        )

    except Exception:
        log_file.close()
        raise

    processes.append(process)
    log_files.append(log_file)

    print(
        f"[STARTED] {stream_name} <- "
        f"{video.parent.name}/{video.name} "
        "[STREAM COPY - NO ENCODING]"
    )

def stop_all():
    global mediamtx_log

    print("\nStopping FFmpeg streams...")

    for process in processes:
        if process.poll() is None:
            process.terminate()

    for process in processes:
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

    for log_file in log_files:
        if not log_file.closed:
            log_file.close()

    if mediamtx_process and mediamtx_process.poll() is None:
        mediamtx_process.terminate()

        try:
            mediamtx_process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            mediamtx_process.kill()
            mediamtx_process.wait()

    if mediamtx_log and not mediamtx_log.closed:
        mediamtx_log.close()

    print("[DONE] All FFmpeg streams stopped.")


def main():
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    if not shutil_which_ffmpeg():
        print("ERROR: FFmpeg is not installed or not in PATH.")
        sys.exit(1)

    try:
        start_mediamtx()

        videos = discover_videos()

        print(f"\nStarting {TOTAL_STREAMS} RTSP streams (stream copy)...")
        print(f"Stream range: live{START_STREAM} to live{END_STREAM}\n")

        for index, video in enumerate(videos):
            stream_number = START_STREAM + index
            start_stream(video, stream_number)
            time.sleep(0.3)

        print("\nAll streams launched using NVIDIA NVENC.")
        print("Press CTRL+C to stop.\n")

        while True:
            time.sleep(2)

            for index, process in enumerate(processes):
                if process.poll() is not None:
                    print(
                        f"[WARNING] live{START_STREAM + index} "
                        f"exited: {process.returncode}"
                    )

    except KeyboardInterrupt:
        pass

    except Exception as exc:
        print(f"\n[ERROR] {exc}")

    finally:
        stop_all()


def shutil_which_ffmpeg():
    from shutil import which
    return which("ffmpeg") is not None


if __name__ == "__main__":
    main()
