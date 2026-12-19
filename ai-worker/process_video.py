import os
import sys
import subprocess


def generate_srt(input_video: str, srt_path: str):
    """Try faster-whisper for Hindi/English captions; fallback to sample cooking captions."""
    try:
        from faster_whisper import WhisperModel
        model = WhisperModel("tiny", device="cpu", compute_type="int8")
        segments, _ = model.transcribe(input_video)
        with open(srt_path, "w", encoding="utf-8") as f:
            for i, seg in enumerate(segments, 1):
                f.write(f"{i}\n00:00:{int(seg.start):02d},000 --> 00:00:{int(seg.end):02d},000\n{seg.text.strip()}\n\n")
        return True
    except Exception:
        with open(srt_path, "w", encoding="utf-8") as f:
            f.write("1\n00:00:00,000 --> 00:00:04,000\nNani's Kitchen AI: Traditional Winter Recipe\n\n")
        return False


def process_video(input_video: str, output_dir: str, session_id: str):
    os.makedirs(output_dir, exist_ok=True)
    srt_path = os.path.join(output_dir, f"{session_id}.srt")
    vert_out = os.path.join(output_dir, f"reel_{session_id}.mp4")
    horiz_out = os.path.join(output_dir, f"horiz_{session_id}.mp4")

    generate_srt(input_video, srt_path)

    # 9:16 Vertical Reel
    subprocess.run([
        "ffmpeg", "-y", "-i", input_video,
        "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
        "-c:v", "libx264", "-preset", "fast", "-c:a", "aac", vert_out
    ], check=False)

    # 16:9 Horizontal Video
    subprocess.run([
        "ffmpeg", "-y", "-i", input_video,
        "-vf", "scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080",
        "-c:v", "libx264", "-preset", "fast", "-c:a", "aac", horiz_out
    ], check=False)

    print(f"Processed {session_id} -> {vert_out}, {horiz_out}")


if __name__ == "__main__":
    if len(sys.argv) < 4:
        print("Usage: python process_video.py <input_video> <output_dir> <session_id>")
        sys.exit(1)
    process_video(sys.argv[1], sys.argv[2], sys.argv[3])

