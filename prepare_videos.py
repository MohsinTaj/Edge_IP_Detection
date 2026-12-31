import subprocess
from pathlib import Path

SOURCE_DIR = Path.home() / "Downloads" / "clips"
OUTPUT_DIR = Path.home() / "Downloads" / "prepared_clips"

EXTENSIONS = {".mp4", ".mkv", ".avi", ".mov", ".m4v", ".webm"}

videos = sorted(
    p for folder in SOURCE_DIR.iterdir()
    if folder.is_dir() and folder.name != "logs"
    for p in folder.iterdir()
    if p.is_file() and p.suffix.lower() in EXTENSIONS
)

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

for index, video in enumerate(videos, 1):

    output_folder = OUTPUT_DIR / video.parent.name
    output_folder.mkdir(parents=True, exist_ok=True)

    output = output_folder / (video.stem + ".mp4")

    if output.exists():
        print(f"[SKIP] {video.name}")
        continue

    print(f"\n[{index}/{len(videos)}] Encoding: {video.name}")

    command = [
        "ffmpeg",
        "-hide_banner",
        "-y",
        "-i", str(video),

        "-vf",
        "fps=20,scale=1280:720:"
        "force_original_aspect_ratio=decrease,"
        "pad=1280:720:(ow-iw)/2:(oh-ih)/2",

        "-c:v", "h264_nvenc",
        "-preset", "p4",
        "-tune", "ull",
        "-b:v", "2M",
        "-maxrate", "2500k",
        "-bufsize", "5M",
        "-profile:v", "high",
        "-pix_fmt", "yuv420p",
        "-g", "100",

        "-an",
        "-movflags", "+faststart",
        str(output)
    ]

    result = subprocess.run(command)

    if result.returncode != 0:
        print(f"[ERROR] Failed: {video.name}")
        break

    print(f"[DONE] {output}")

print("\nVideo preparation finished.")
