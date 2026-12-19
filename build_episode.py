#!/usr/bin/env python3
"""Generate a natural German female-voice MP3 episode (Gemini TTS free tier with edge-tts fallback) and update feed.xml."""
import argparse
import base64
import datetime
import email.utils
import json
import os
import shutil
import subprocess
import tempfile
import urllib.request
import wave
import xml.etree.ElementTree as ET
from pathlib import Path

BASE_URL = "https://gwk0815.github.io/finance-briefing-rss"
COVER_URL = f"{BASE_URL}/cover.png"
EPISODES_DIR = Path("episodes")
META_FILE = Path("episodes.json")
FEED_FILE = Path("feed.xml")
GEMINI_VOICE = "Kore"
GEMINI_TTS_MODEL = "gemini-2.5-flash-preview-tts"
EDGE_VOICE = "de-DE-SeraphinaMultilingualNeural"
RATE = "+0%"
MAX_EPISODES = 12


def chunk_text(text: str, max_chars: int = 3500) -> list[str]:
    """Split text cleanly at paragraph or sentence boundaries for TTS chunking."""
    paragraphs = [p.strip() for p in text.split("\n") if p.strip()]
    chunks: list[str] = []
    current = ""
    for para in paragraphs:
        if len(para) > max_chars:
            for sentence in para.replace(". ", ".\n").split("\n"):
                sentence = sentence.strip()
                if not sentence:
                    continue
                if len(current) + len(sentence) + 1 <= max_chars:
                    current = f"{current} {sentence}".strip()
                else:
                    if current:
                        chunks.append(current)
                    current = sentence
        elif len(current) + len(para) + 2 <= max_chars:
            current = f"{current}\n\n{para}".strip()
        else:
            if current:
                chunks.append(current)
            current = para
    if current:
        chunks.append(current)
    return chunks


def generate_mp3_gemini(text: str, out_path: Path, api_key: str, voice: str = GEMINI_VOICE) -> int:
    """Use Gemini TTS free-tier API (no billing account = hard free cap) and encode to MP3 via ffmpeg."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_TTS_MODEL}:generateContent?key={api_key}"
    chunks = chunk_text(text, max_chars=3500)
    print(f"Generating Gemini TTS ({voice}) across {len(chunks)} chunk(s)...")

    pcm_parts: list[bytes] = []
    for idx, chunk in enumerate(chunks, 1):
        prompt = (
            "Lies den folgenden Text als natürliche, klare, freundliche deutsche Nachrichtensprecherin vor. "
            "Sprich englische Fachbegriffe und Firmennamen flüssig und natürlich aus. Kein Intro hinzufügen.\n\n"
            f"{chunk}"
        )
        payload = json.dumps(
            {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "responseModalities": ["AUDIO"],
                    "speechConfig": {
                        "voiceConfig": {
                            "prebuiltVoiceConfig": {"voiceName": voice}
                        }
                    },
                },
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=180) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        b64_audio = data["candidates"][0]["content"]["parts"][0]["inlineData"]["data"]
        pcm_parts.append(base64.b64decode(b64_audio))
        print(f"  Chunk {idx}/{len(chunks)} OK")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp_wav:
        wav_path = Path(tmp_wav.name)
    try:
        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)  # 16-bit PCM
            wf.setframerate(24000)
            for part in pcm_parts:
                wf.writeframes(part)
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(wav_path), "-codec:a", "libmp3lame", "-b:a", "96k", str(out_path)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    finally:
        if wav_path.exists():
            wav_path.unlink()

    return out_path.stat().st_size


def generate_mp3_edge(text: str, out_path: Path, voice: str = EDGE_VOICE, rate: str = RATE) -> int:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    edge_tts = shutil.which("edge-tts") or "/home/antigravity/.local/bin/edge-tts"
    cmd = [
        edge_tts,
        "--voice",
        voice,
        f"--rate={rate}",
        "--text",
        text,
        "--write-media",
        str(out_path),
    ]
    subprocess.run(cmd, check=True)
    return out_path.stat().st_size


def generate_mp3(text: str, out_path: Path, voice: str = GEMINI_VOICE, rate: str = RATE) -> int:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if api_key and not voice.startswith("de-DE-"):
        try:
            return generate_mp3_gemini(text, out_path, api_key, voice)
        except Exception as e:
            print(f"Gemini TTS failed ({e}); falling back to edge-tts ({EDGE_VOICE}).")
            return generate_mp3_edge(text, out_path, EDGE_VOICE, rate)
    elif api_key:
        try:
            return generate_mp3_gemini(text, out_path, api_key, GEMINI_VOICE)
        except Exception as e:
            print(f"Gemini TTS failed ({e}); falling back to edge-tts ({voice}).")
    return generate_mp3_edge(text, out_path, voice if voice.startswith("de-DE-") else EDGE_VOICE, rate)


def prune_old_episodes(episodes: list[dict], max_keep: int = MAX_EPISODES) -> list[dict]:
    sorted_eps = sorted(episodes, key=lambda x: x["date"], reverse=True)
    kept = sorted_eps[:max_keep]
    removed = sorted_eps[max_keep:]
    for ep in removed:
        p = Path(ep["file"])
        if p.exists():
            p.unlink()
            print(f"Removed old episode file: {p}")
    return kept


def rebuild_feed(episodes: list[dict]) -> None:
    ET.register_namespace("itunes", "http://www.itunes.com/dtds/podcast-1.0.dtd")
    rss = ET.Element(
        "rss",
        {
            "version": "2.0",
            "xmlns:itunes": "http://www.itunes.com/dtds/podcast-1.0.dtd",
        },
    )
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = "Wochenend-Finanzbriefing"
    ET.SubElement(channel, "link").text = BASE_URL
    ET.SubElement(channel, "description").text = (
        "Kompaktes Wochenend-Finanzbriefing ohne Umschweife: DLF-Nachrichtenlage, "
        "Marktüberblick, wichtigste Trends & Investment-Ideen, Aktien im Fokus und Wochenausblick."
    )
    ET.SubElement(channel, "language").text = "de-de"
    ET.SubElement(channel, "itunes:author").text = "Personal Assistant"
    ET.SubElement(channel, "itunes:explicit").text = "false"
    ET.SubElement(channel, "itunes:image", {"href": COVER_URL})
    category = ET.SubElement(channel, "itunes:category", {"text": "Business"})
    ET.SubElement(category, "itunes:category", {"text": "Investing"})

    for ep in sorted(episodes, key=lambda x: x["date"], reverse=True):
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = ep["title"]
        ET.SubElement(item, "description").text = ep["description"]
        ET.SubElement(item, "pubDate").text = ep["pub_date"]
        ET.SubElement(item, "guid", {"isPermaLink": "false"}).text = ep["guid"]
        ET.SubElement(
            item,
            "enclosure",
            {
                "url": f"{BASE_URL}/{ep['file']}",
                "length": str(ep["size"]),
                "type": "audio/mpeg",
            },
        )
        if ep.get("duration"):
            ET.SubElement(item, "itunes:duration").text = ep["duration"]

    tree = ET.ElementTree(rss)
    ET.indent(tree, space="  ")
    tree.write(FEED_FILE, encoding="utf-8", xml_declaration=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default=datetime.date.today().isoformat())
    parser.add_argument("--title", required=True)
    parser.add_argument("--description", required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--text")
    group.add_argument("--text-file")
    parser.add_argument("--duration", default="")
    parser.add_argument("--voice", default=GEMINI_VOICE)
    parser.add_argument("--rate", default=RATE)
    parser.add_argument("--max-episodes", type=int, default=MAX_EPISODES)
    args = parser.parse_args()

    text = Path(args.text_file).read_text(encoding="utf-8") if args.text_file else args.text
    out_path = EPISODES_DIR / f"{args.date}.mp3"
    size = generate_mp3(text, out_path, args.voice, args.rate)

    episodes = json.loads(META_FILE.read_text(encoding="utf-8")) if META_FILE.exists() else []
    episodes = [e for e in episodes if e["date"] != args.date]
    pub_date = email.utils.format_datetime(datetime.datetime.now(datetime.timezone.utc))
    episodes.append(
        {
            "date": args.date,
            "title": args.title,
            "description": args.description,
            "file": out_path.as_posix(),
            "size": size,
            "duration": args.duration,
            "pub_date": pub_date,
            "guid": f"finance-briefing-{args.date}",
        }
    )
    episodes = prune_old_episodes(episodes, args.max_episodes)
    META_FILE.write_text(json.dumps(episodes, ensure_ascii=False, indent=2), encoding="utf-8")
    rebuild_feed(episodes)
    print(f"Generated {out_path} ({size} bytes), kept {len(episodes)} episodes, updated {FEED_FILE}")


if __name__ == "__main__":
    main()
