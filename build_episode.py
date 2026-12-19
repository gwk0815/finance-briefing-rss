#!/usr/bin/env python3
"""Generate a German female-voice MP3 episode and update feed.xml for YouTube Music."""
import argparse
import datetime
import email.utils
import json
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

BASE_URL = "https://gwk0815.github.io/finance-briefing-rss"
COVER_URL = f"{BASE_URL}/cover.png"
EPISODES_DIR = Path("episodes")
META_FILE = Path("episodes.json")
FEED_FILE = Path("feed.xml")
VOICE = "de-DE-SeraphinaMultilingualNeural"
RATE = "+0%"
MAX_EPISODES = 12


def generate_mp3(text: str, out_path: Path, voice: str = VOICE, rate: str = RATE) -> int:
    import shutil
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
        "15-minütiges Wochenend-Finanzbriefing: Marktrückblick, Alles auf Aktien, "
        "Deffner & Zschäpitz, Handelsblatt, Jan Beckers, Philipp Klöckner, "
        "Aktien im Fokus und Wochenausblick."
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
    parser.add_argument("--voice", default=VOICE)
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
