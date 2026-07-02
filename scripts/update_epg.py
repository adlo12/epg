from __future__ import annotations

import csv
import re
import shutil
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
PUBLIC = ROOT / "public"

SOURCE_URL = "https://raw.githubusercontent.com/370network/skylink-xmltv/refs/heads/main/a3b_a1.xml"
SAROS_TVG_IDS_URL = "https://raw.githubusercontent.com/Saros72/365-EPG-Generator/main/sources_ids/all_channels_tvg_ids.txt"
TVSMS_PROGRAM_URL = "http://programandroid.365dni.cz/android/v6-program.php"
TVSMS_USER_AGENT = "SMSTVP/1.7.3 (242;cs_CZ) ID/ef284441-c1cd-4f9e-8e30-f5d8b1ac170c HW/Redmi Note 7 Android/10 (QKQ1.190910.002)"
CHANNEL_MAP = DATA / "playlistTV_channels.csv"
SOURCE_EPG = DATA / "skylink_source.xml"
SAROS_TVG_IDS = DATA / "saros_all_channels_tvg_ids.txt"
PUBLIC_EPG = PUBLIC / "epg.xml"
MATCH_REPORT = PUBLIC / "skylink_epg_matches.csv"
STATUS = PUBLIC / "status.txt"

TIME_SHIFT_HOURS = 2
TVSMS_DAYS_BACK = 1
TVSMS_DAYS_FORWARD = 5
BRATISLAVA = ZoneInfo("Europe/Bratislava")
CHANNEL_SHIFT_MINUTES = {
    "8-markiza": -10,
}
TIME_RE = re.compile(r"^(\d{14})(?:\s*([+-]\d{4}))?$")

ALIASES = {
    "jednotka": ["stvr 1", "rtvs jednotka", "jednotka hd", "stv1", "stv 1"],
    "dvojka": ["stvr 2", "rtvs dvojka", "dvojka hd", "stv2", "stv 2"],
    "markiza": ["markiza hd", "tv markiza"],
    "markiza klasik": ["markiza klasik"],
    "markiza krimi": ["markiza krimi"],
    "doma": ["tv doma", "doma hd"],
    "dajto": ["tv dajto", "dajto hd"],
    "joj": ["joj hd", "tv joj"],
    "joj plus": ["plus hd", "joj plus hd", "plus"],
    "joj cinema": ["joj cinema hd"],
    "joj sport": ["joj sport hd"],
    "joj sport 2": ["joj sport 2 hd"],
    "joj 24": ["joj 24 hd"],
    "joj svet": ["joj svet"],
    "joj family": ["joj family hd"],
    "ta3": ["ta3 hd"],
    "ct1": ["ct 1", "ct1 hd", "ct 1 hd"],
    "ct2": ["ct 2", "ct2 hd", "ct 2 hd"],
    "ct24": ["ct 24", "ct24 hd", "ct 24 hd"],
    "ct sport": ["ct sport hd"],
    "ct art": ["ct art", "ct d art"],
    "nova": ["nova hd", "tv nova"],
    "nova action": ["nova action hd"],
    "nova cinema": ["nova cinema hd"],
    "nova fun": ["nova fun hd"],
    "nova lady": ["nova lady hd"],
    "prima": ["prima hd"],
    "prima cool": ["prima cool hd"],
    "prima love": ["prima love hd"],
    "prima zoom": ["prima zoom hd"],
    "prima max": ["prima max hd"],
    "cnn prima news": ["cnn prima news hd"],
    "sport 1": ["sport 1 sk hd", "sport 1 hd"],
    "sport 2": ["sport 2 hd"],
    "arena sport 1": ["arena sport 1 hd"],
    "arena sport 2": ["arena sport 2 hd"],
    "nova sport 1": ["nova sport 1 hd"],
    "nova sport 2": ["nova sport 2 hd"],
    "nova sport 3": ["nova sport 3 hd"],
    "nova sport 4": ["nova sport 4 hd"],
    "nova sport 5": ["nova sport 5 hd"],
    "nova sport 6": ["nova sport 6 hd"],
}


def norm(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "").encode("ascii", "ignore").decode("ascii")
    value = value.lower().replace("&", " and ").replace("+", " plus ")
    value = re.sub(r"\([^)]*\)", " ", value)
    value = re.sub(r"\b(hd|sd|sk|cz|neu|tv)\b", " ", value)
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def keys_for_playlist(row: dict[str, str]) -> set[str]:
    names = {row.get("name", ""), row.get("tvg-name", ""), row.get("xmltv-id", "").split("-", 1)[-1]}
    keys = {norm(name) for name in names if name}
    for key in list(keys):
        keys.update(norm(alias) for alias in ALIASES.get(key, []))
    return {key for key in keys if key}


def shift_xmltv_time(value: str, channel_id: str) -> str:
    match = TIME_RE.match(value.strip())
    if not match:
        return value
    stamp, offset = match.groups()
    shifted = datetime.strptime(stamp, "%Y%m%d%H%M%S") + timedelta(
        hours=TIME_SHIFT_HOURS,
        minutes=CHANNEL_SHIFT_MINUTES.get(channel_id, 0),
    )
    return shifted.strftime("%Y%m%d%H%M%S") + (f" {offset}" if offset else "")


def download_source() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(SOURCE_URL, timeout=120) as response:
        with SOURCE_EPG.open("wb") as handle:
            shutil.copyfileobj(response, handle)
    with urllib.request.urlopen(SAROS_TVG_IDS_URL, timeout=60) as response:
        with SAROS_TVG_IDS.open("wb") as handle:
            shutil.copyfileobj(response, handle)


def load_tvsms_ids(playlist_rows: list[dict[str, str]]) -> dict[str, str]:
    target_ids = {row["xmltv-id"] for row in playlist_rows}
    tvsms_ids: dict[str, str] = {}
    for line in SAROS_TVG_IDS.read_text(encoding="utf-8", errors="replace").splitlines():
        if ":" not in line:
            continue
        _, value = line.split(":", 1)
        value = value.strip()
        if value not in target_ids:
            continue
        match = re.match(r"^(\d+)-", value)
        if match:
            tvsms_ids[value] = match.group(1)
    return tvsms_ids


def tvsms_time(value: str) -> str:
    dt = datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=BRATISLAVA)
    return dt.strftime("%Y%m%d%H%M%S %z")


def fetch_tvsms_programmes(id_tv: str, target_id: str) -> list[ET.Element]:
    programmes: list[ET.Element] = []
    today = datetime.now(BRATISLAVA).date()
    headers = {"User-Agent": TVSMS_USER_AGENT}
    for offset in range(-TVSMS_DAYS_BACK, TVSMS_DAYS_FORWARD + 1):
        day = today + timedelta(days=offset)
        url = f"{TVSMS_PROGRAM_URL}?datum={day:%Y-%m-%d}&id_tv={id_tv}"
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = response.read()
        except Exception:
            continue
        try:
            root = ET.fromstring(payload)
        except ET.ParseError:
            continue
        for item in root.findall("p"):
            start = item.attrib.get("o")
            stop = item.attrib.get("d")
            title = (item.findtext("n") or "").strip()
            if not start or not stop or not title:
                continue
            programme = ET.Element(
                "programme",
                {
                    "start": tvsms_time(start),
                    "stop": tvsms_time(stop),
                    "channel": target_id,
                },
            )
            ET.SubElement(programme, "title", {"lang": "cs"}).text = title
            desc = (item.findtext("k") or "").strip()
            if desc:
                ET.SubElement(programme, "desc", {"lang": "cs"}).text = desc
            category = (item.findtext("t") or "").strip()
            if category:
                ET.SubElement(programme, "category", {"lang": "cs"}).text = category
            programmes.append(programme)
    return programmes


def main() -> None:
    PUBLIC.mkdir(parents=True, exist_ok=True)
    download_source()

    playlist_rows = list(csv.DictReader(CHANNEL_MAP.open(encoding="utf-8-sig")))
    source_root = ET.parse(SOURCE_EPG).getroot()

    epg_by_key: dict[str, list[ET.Element]] = defaultdict(list)
    for channel in source_root.findall("channel"):
        names = [display.text or "" for display in channel.findall("display-name")]
        names.append(channel.attrib.get("id", ""))
        for name in names:
            key = norm(name)
            if key:
                epg_by_key[key].append(channel)

    matches: list[dict[str, str]] = []
    source_to_target: dict[str, str] = {}

    for row in playlist_rows:
        target_id = row["xmltv-id"]
        found: ET.Element | None = None
        matched_key = ""
        for key in keys_for_playlist(row):
            candidates = epg_by_key.get(key, [])
            if candidates:
                found = candidates[0]
                matched_key = key
                break
        if found is None:
            continue
        source_id = found.attrib["id"]
        if source_id in source_to_target:
            continue
        source_to_target[source_id] = target_id
        display_names = " | ".join(display.text or "" for display in found.findall("display-name")[:4])
        matches.append(
            {
                "playlist_xmltv_id": target_id,
                "playlist_name": row.get("name", ""),
                "epg_source_id": source_id,
                "epg_display_names": display_names,
                "matched_key": matched_key,
            }
        )

    target_names = {row["xmltv-id"]: row.get("name", row["xmltv-id"]) for row in playlist_rows}
    mapped_root = ET.Element("tv", source_root.attrib)
    covered_targets: set[str] = set()

    for source_channel in source_root.findall("channel"):
        source_id = source_channel.attrib.get("id", "")
        target_id = source_to_target.get(source_id)
        if not target_id:
            continue
        target_channel = ET.SubElement(mapped_root, "channel", {"id": target_id})
        ET.SubElement(target_channel, "display-name").text = target_names.get(target_id, target_id)
        for icon in source_channel.findall("icon"):
            target_channel.append(icon)
        covered_targets.add(target_id)

    programme_count = 0
    starts: list[str] = []
    stops: list[str] = []
    skylink_programme_targets: set[str] = set()
    for programme in source_root.findall("programme"):
        source_id = programme.attrib.get("channel", "")
        target_id = source_to_target.get(source_id)
        if not target_id:
            continue
        programme.set("channel", target_id)
        for attr in ("start", "stop"):
            if attr in programme.attrib:
                programme.set(attr, shift_xmltv_time(programme.attrib[attr], target_id))
        starts.append(programme.attrib.get("start", ""))
        stops.append(programme.attrib.get("stop", ""))
        mapped_root.append(programme)
        programme_count += 1
        skylink_programme_targets.add(target_id)

    tvsms_ids = load_tvsms_ids(playlist_rows)
    tvsms_channels = 0
    tvsms_programmes = 0
    for target_id, id_tv in sorted(tvsms_ids.items()):
        if target_id in skylink_programme_targets:
            continue
        programmes = fetch_tvsms_programmes(id_tv, target_id)
        if not programmes:
            continue
        if target_id not in covered_targets:
            target_channel = ET.SubElement(mapped_root, "channel", {"id": target_id})
            ET.SubElement(target_channel, "display-name").text = target_names.get(target_id, target_id)
            covered_targets.add(target_id)
        tvsms_channels += 1
        matches.append(
            {
                "playlist_xmltv_id": target_id,
                "playlist_name": target_names.get(target_id, target_id),
                "epg_source_id": f"tvsms-{id_tv}",
                "epg_display_names": target_names.get(target_id, target_id),
                "matched_key": "tvsms exact tvg-id",
            }
        )
        for programme in programmes:
            starts.append(programme.attrib.get("start", ""))
            stops.append(programme.attrib.get("stop", ""))
            mapped_root.append(programme)
            programme_count += 1
            tvsms_programmes += 1

    ET.indent(mapped_root, space="  ")
    ET.ElementTree(mapped_root).write(PUBLIC_EPG, encoding="utf-8", xml_declaration=True)
    ET.parse(PUBLIC_EPG)

    with MATCH_REPORT.open("w", encoding="utf-8-sig", newline="") as handle:
        fieldnames = ["playlist_xmltv_id", "playlist_name", "epg_source_id", "epg_display_names", "matched_key"]
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(matches)

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    STATUS.write_text(
        "\n".join(
            [
                f"updated={now}",
                f"source={SOURCE_URL}",
                f"time_shift_hours={TIME_SHIFT_HOURS}",
                f"channel_shift_minutes={CHANNEL_SHIFT_MINUTES}",
                f"matched_channels={len(matches)}",
                f"tvsms_channels={tvsms_channels}",
                f"tvsms_programmes={tvsms_programmes}",
                f"programmes={programme_count}",
                f"first_start={min(starts) if starts else ''}",
                f"last_stop={max(stops) if stops else ''}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    print(STATUS.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
