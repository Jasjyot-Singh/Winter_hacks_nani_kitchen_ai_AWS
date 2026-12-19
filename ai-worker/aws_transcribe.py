"""Opt-in Amazon Transcribe integration for Nani's Kitchen AI.

Activated only when NANI_USE_AWS_TRANSCRIBE=true and NANI_S3_BUCKET is configured.
Uploads denoised 16kHz mono MP3 to S3 via aws_storage, runs an async Transcribe job
with Indian English / Hindi / Marathi support + optional Culinary Custom Vocabulary,
and converts word-level results into transcriber.py's segment/word schema.
Always degrades cleanly to None on errors so Whisper fallbacks run uninterrupted.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.request

_PY_DEPS = os.environ.get("NANI_PY_DEPS", r"D:\py_deps")
if os.path.isdir(_PY_DEPS) and _PY_DEPS not in sys.path:
    sys.path.append(_PY_DEPS)

CULINARY_VOCAB_WORDS = [
    "ghee", "gajar", "halwa", "kadhai", "khoya", "mawa", "til", "gud", "jaggery",
    "chapati", "sabzi", "tadka", "masala", "elaichi", "cardamom", "saffron",
    "thoda", "chammach", "katori", "chutki", "andaaz", "gnocchi", "pecorino",
]


def is_transcribe_enabled() -> bool:
    return os.environ.get("NANI_USE_AWS_TRANSCRIBE", "false").strip().lower() in ("1", "true", "yes", "on")


def get_region_name() -> str:
    return os.environ.get("AWS_REGION", "ap-south-1").strip() or "ap-south-1"


def parse_transcribe_json(data: dict) -> list[dict]:
    """Convert AWS Transcribe results.items JSON into [{start, end, text, words}] segments."""
    items = (data or {}).get("results", {}).get("items", [])
    segments, cur_words, cur_tokens = [], [], []

    def _flush():
        if not cur_words:
            return
        text = " ".join(cur_tokens).strip()
        if text:
            segments.append({
                "start": round(cur_words[0]["start"], 2),
                "end": round(cur_words[-1]["end"], 2),
                "text": text,
                "words": list(cur_words),
            })
        cur_words.clear()
        cur_tokens.clear()

    for item in items:
        alts = item.get("alternatives") or []
        val = str((alts[0] if alts else {}).get("content", "")).strip()
        if not val:
            continue
        itype = item.get("type")
        if itype == "pronunciation":
            if "start_time" not in item or "end_time" not in item:
                continue
            st = round(float(item["start_time"]), 3)
            en = round(float(item["end_time"]), 3)
            # Split long pauses (> 1.1s) cleanly into natural segments
            if cur_words and (st - cur_words[-1]["end"] > 1.1 or len(cur_words) >= 16):
                _flush()
            w = {"word": val, "start": st, "end": max(st + 0.05, en)}
            cur_words.append(w)
            cur_tokens.append(val)
        elif itype == "punctuation" and cur_tokens:
            cur_tokens[-1] = cur_tokens[-1] + val
            if val in (".", "?", "!") or len(cur_words) >= 14:
                _flush()

    _flush()
    return segments


def ensure_culinary_vocabulary(vocab_name: str = "nanis-kitchen-culinary-en", language_code: str = "en-IN") -> bool:
    """Create a Custom Vocabulary for Indian cooking terms if it does not already exist."""
    try:
        import boto3

        tc = boto3.client("transcribe", region_name=get_region_name())
        existing = {v.get("VocabularyName") for v in tc.list_vocabularies(NameContains=vocab_name).get("Vocabularies", [])}
        if vocab_name in existing:
            return True
        tc.create_vocabulary(
            VocabularyName=vocab_name,
            LanguageCode=language_code,
            Phrases=CULINARY_VOCAB_WORDS,
        )
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[AWS Transcribe] Custom vocabulary skipped ({exc})", flush=True)
        return False


def transcribe_audio_with_aws(
    mp3_path: str,
    language: str = "en",
    job_prefix: str = "nani",
    max_wait_sec: int = 180,
) -> dict | None:
    """Upload MP3 to S3, run AWS Transcribe, and return {segments, identifiedLanguage} or None."""
    if not is_transcribe_enabled() or not mp3_path or not os.path.exists(mp3_path):
        return None
    try:
        import boto3
        from aws_storage import get_bucket_name, upload_file_to_s3

        if not get_bucket_name():
            return None
        job_name = f"{job_prefix}_{int(time.time() * 1000) % 100000000}"
        s3_key = f"transcribe-audio/{job_name}.mp3"
        up = upload_file_to_s3(mp3_path, s3_key, content_type="audio/mpeg")
        if not up:
            return None

        tc = boto3.client("transcribe", region_name=get_region_name())
        lang_norm = str(language or "en").strip().lower()
        lang_map = {"en": "en-IN", "hi": "hi-IN", "mr": "mr-IN"}
        kwargs: dict = {
            "TranscriptionJobName": job_name,
            "Media": {"MediaFileUri": up["s3Uri"]},
            "MediaFormat": "mp3",
        }
        if lang_norm in lang_map:
            kwargs["LanguageCode"] = lang_map[lang_norm]
        else:
            kwargs["IdentifyLanguage"] = True
            kwargs["LanguageOptions"] = ["en-IN", "hi-IN", "mr-IN"]

        vocab = os.environ.get("NANI_TRANSCRIBE_VOCAB", "").strip()
        if vocab and kwargs.get("LanguageCode") == "en-IN":
            kwargs["Settings"] = {"VocabularyName": vocab}

        tc.start_transcription_job(**kwargs)
        deadline = time.time() + max_wait_sec
        while time.time() < deadline:
            job = tc.get_transcription_job(TranscriptionJobName=job_name)["TranscriptionJob"]
            status = job.get("TranscriptionJobStatus")
            if status == "COMPLETED":
                uri = job["Transcript"]["TranscriptFileUri"]
                with urllib.request.urlopen(uri, timeout=25) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                segs = parse_transcribe_json(payload)
                if not segs:
                    return None
                return {
                    "segments": segs,
                    "identifiedLanguage": job.get("LanguageCode", lang_norm),
                    "jobName": job_name,
                    "s3Uri": up["s3Uri"],
                }
            if status == "FAILED":
                print(f"[AWS Transcribe] Job failed: {job.get('FailureReason', 'unknown')}", flush=True)
                return None
            time.sleep(3)
        print(f"[AWS Transcribe] Job timed out after {max_wait_sec}s; falling back.", flush=True)
        return None
    except Exception as exc:  # noqa: BLE001
        print(f"[AWS Transcribe] Fallback triggered ({exc})", flush=True)
        return None

