#!/usr/bin/env python3
"""Generate a German female-voice MP3 episode and update feed.xml for YouTube Music."""
import argparse
import datetime
import email.utils
import json
import os
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

BASE_URL = "https://gwk0815.github.io/finance-briefing-rss"
EPISODES_DIR = Path("episodes")
META_FILE = Path("episodes.json")
FEED_FILE = Path("feed.xml")
VOICE = "de-DE-KatjaNeural"


def generate_mp3(text: str, out_path: Path, voice: str = VOICE) -> int:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    edge_tts = "/home/antigravity/.local/bin/edge-tts"
    cmd = [edge_tts, "--voice", voice, "--text", text, "--write-media", str(out_path)]
    subprocess.run(cmd, check=True)
    return out_path.stat().st_size


def rebuild_feed(episodes: list[dict]) -> None:
    ET.register_namespace("itunes", "http://www.itunes.com/dtds/podcast-1.0.dtd")
    rss = ET.Element("rss", {"version": "2.0", "xmlns:itunes": "http://www.itunes.com/dtds/podcast-1.0.dtd"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = "Wochenend-Finanzbriefing"
    ET.SubElement(channel, "link").text = BASE_URL
    ET.SubElement(channel, "description").text = (
        "Automatisierte Audio-Zusammenfassung der Wochenend-Folgen von Alles auf Aktien, "
        "Deffner & Zschäpitz, Handelsblatt, Jan Beckers und Philipp Klöckner."
    )
    ET.SubElement(channel, "language").text = "de-de"
    ET.SubElement(channel, "itunes:author").text = "Personal Assistant"
    ET.SubElement(channel, "itunes:explicit").text = "false"

    for ep in sorted(episodes, key=lambda x: x["date"], reverse=True):
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = ep["title"]
        ET.SubElement(item, "description").text = ep["description"]
        ET.SubElement(item, "pubDate").text = ep["pub_date"]
        ET.SubElement(item, "guid", {"isPermaLink": "false"}).text = ep["guid"]
        ET.SubElement(
            item,
            "enclosure",
            {"url": f"{BASE_URL}/{ep['file']}", "length": str(ep["size"]), "type": "audio/mpeg"},
        )

    tree = ET.ElementTree(rss)
    ET.indent(tree, space="  ")
    tree.write(FEED_FILE, encoding="utf-8", xml_declaration=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default=datetime.date.today().isoformat())
    parser.add_argument("--title", required=True)
    parser.add_argument("--description", required=True)
    parser.add_argument("--text", required=True)
    parser.add_argument("--voice", default=VOICE)
    args = parser.parse_args()

    out_path = EPISODES_DIR / f"{args.date}.mp3"
    size = generate_mp3(args.text, out_path, args.voice)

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
            "pub_date": pub_date,
            "guid": f"finance-briefing-{args.date}",
        }
    )
    META_FILE.write_text(json.dumps(episodes, ensure_ascii=False, indent=2), encoding="utf-8")
    rebuild_feed(episodes)
    print(f"Generated {out_path} ({size} bytes) and updated {FEED_FILE}")


if __name__ == "__main__":
    main()
