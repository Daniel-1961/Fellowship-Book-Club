from __future__ import annotations

import hashlib
import html
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import Any


class TGMessageParser(HTMLParser):
    """Parse Telegram Desktop HTML export files into message dicts."""

    def __init__(self) -> None:
        super().__init__()
        self.messages: list[dict[str, Any]] = []
        self.cur: dict[str, Any] | None = None
        self.div_stack: list[list[str]] = []
        self.capture_target: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_d = {k: (v or "") for k, v in attrs}
        classes = attr_d.get("class", "").split()
        if tag == "div":
            self.div_stack.append(classes)
            if "message" in classes and "default" in classes:
                self.cur = {
                    "id": attr_d.get("id", ""),
                    "date": "",
                    "from": "",
                    "text": [],
                    "links": [],
                    "media_title": "",
                    "media_kind": "",
                }
            elif self.cur is not None:
                if "date" in classes and "details" in classes:
                    self.cur["date"] = attr_d.get("title", "")
                elif "from_name" in classes:
                    self.capture_target = "from"
                elif "text" in classes:
                    self.capture_target = "text"
                elif "media" in classes:
                    for c in classes:
                        if c.startswith("media_"):
                            self.cur["media_kind"] = c
                elif "title" in classes and "bold" in classes:
                    self.capture_target = "media_title"
        elif tag == "br" and self.cur is not None and self.capture_target == "text":
            self.cur["text"].append("\n")
        elif tag == "a" and self.cur is not None and self.capture_target == "text":
            href = attr_d.get("href", "")
            if href and not href.startswith(("#", "tg://", "tel:")):
                self.cur["links"].append(href)

    def handle_endtag(self, tag: str) -> None:
        if tag == "div" and self.div_stack:
            classes = self.div_stack.pop()
            if self.cur is not None:
                if (
                    "from_name" in classes
                    or "text" in classes
                    or ("title" in classes and "bold" in classes)
                ):
                    self.capture_target = None
                if "message" in classes and "default" in classes:
                    self.cur["text"] = html.unescape("".join(self.cur["text"])).strip()
                    self.cur["from"] = " ".join(self.cur["from"].split())
                    self.cur["media_title"] = " ".join(self.cur["media_title"].split())
                    self.messages.append(self.cur)
                    self.cur = None

    def handle_data(self, data: str) -> None:
        if self.cur is not None and self.capture_target:
            if self.capture_target == "text":
                self.cur["text"].append(data)
            elif self.capture_target == "from":
                self.cur["from"] += data
            elif self.capture_target == "media_title":
                self.cur["media_title"] += data


def load_messages(export_dir: Path) -> dict[str, dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    html_files = sorted(
        export_dir.glob("messages*.html"),
        key=lambda p: 0 if p.name == "messages.html" else int(re.search(r"\d+", p.stem).group()),
    )
    for fpath in html_files:
        parser = TGMessageParser()
        parser.feed(fpath.read_text(encoding="utf-8"))
        for msg in parser.messages:
            msg["file"] = fpath.name
            by_id[msg["id"]] = msg
    return by_id


def clean_text(text: str) -> str:
    text = text.replace("\xa0", " ").replace("\u200b", "")
    lines = [re.sub(r"[ \t]+$", "", ln) for ln in text.splitlines()]
    out = "\n".join(lines)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


def merge_texts(msgs: dict[str, dict[str, Any]], ids: list[str]) -> tuple[str, str, str]:
    chunks = []
    date_str = ""
    ext_url = ""
    for mid in ids:
        m = msgs.get(mid)
        if not m:
            continue
        if not date_str and m["date"]:
            date_str = m["date"][:10]
        if not ext_url and m["links"]:
            for link in m["links"]:
                if any(d in link for d in ("telegra.ph", "bibleref.com", "gotquestions.org", "bible.com")):
                    ext_url = link
                    break
        t = clean_text(m["text"])
        if t:
            chunks.append(t)
    return "\n\n".join(chunks), date_str, ext_url


def make_item(
    code: str,
    section: str,
    series: str,
    part_key: str,
    part_order: int,
    item_type: str,
    title: str,
    content_text: str,
    source_date: str = "",
    external_url: str = "",
) -> dict[str, Any]:
    return {
        "resource_code": code,
        "section": section,
        "series": series,
        "part_key": part_key,
        "part_order": part_order,
        "item_type": item_type,
        "title": title,
        "content_text": content_text,
        "external_url": external_url,
        "source_date": source_date,
    }


def extract_all(export_dir: Path) -> list[dict[str, Any]]:
    msgs = load_messages(export_dir)
    items: list[dict[str, Any]] = []

    # 1. ROMANS STUDY (chronological passage order, Questions & Summary per part)
    romans_spec: list[tuple[str, list[str], list[str]]] = [
        ("Romans 1:1-7", ["message2373"], []),
        ("Romans 1:8-17", ["message2432"], []),
        ("Romans 1:18-25", ["message2449"], []),
        ("Romans 1:26-32", ["message2457"], []),
        ("Romans 2:1-5", ["message2501"], []),
        ("Romans 2:6-11", ["message2509"], []),
        ("Romans 2:17-24", ["message2565"], ["message2573"]),
        ("Romans 2:25-29", ["message2567"], ["message2577"]),
        ("Romans 3:1-8", ["message2575"], ["message2581"]),
        ("Romans 3:9-20", ["message2584"], ["message2589"]),
        ("Romans 3:21-26", ["message2590"], []),
        ("Romans 4:1-8", ["message2636"], ["message2682", "message2683"]),
        ("Romans 4:16-25", ["message2742"], ["message2771"]),
        ("Romans 5:1-5", ["message2772"], ["message2798"]),
        ("Romans 5:6-11", ["message2801"], ["message2813"]),
        ("Romans 5:12-16", ["message2817"], ["message2828"]),
        ("Romans 5:15-21", ["message2830"], ["message2835"]),
        ("Romans 6:1-11", [], ["message3043"]),
        ("Romans 6:12-18", ["message3045"], ["message3050"]),
        ("Romans 6:19-23", ["message3051"], ["message3060"]),
        ("Romans 7:1-6", ["message3061"], ["message3070"]),
        ("Romans 7:7-12", ["message3072"], ["message3079"]),
        ("Romans 7:13-20", ["message3085"], ["message3090"]),
        ("Romans 7:21-25", ["message3094"], []),
        ("Romans 13:11-14", ["message155"], []),
    ]
    for idx, (part, q_ids, s_ids) in enumerate(romans_spec, start=1):
        slug = re.sub(r"[^a-z0-9]+", "_", part.lower()).strip("_")
        if q_ids:
            txt, dt, url = merge_texts(msgs, q_ids)
            if txt:
                items.append(
                    make_item(
                        f"BS-ROM-{idx:02d}-Q",
                        "romans",
                        "Romans Study",
                        part,
                        idx,
                        "questions",
                        f"{part} - Discussion Questions",
                        txt,
                        dt,
                        url,
                    )
                )
        if s_ids:
            txt, dt, url = merge_texts(msgs, s_ids)
            if txt:
                items.append(
                    make_item(
                        f"BS-ROM-{idx:02d}-S",
                        "romans",
                        "Romans Study",
                        part,
                        idx,
                        "summary",
                        f"{part} - Summary",
                        txt,
                        dt,
                        url,
                    )
                )

    # 2. HEBREWS STUDY (messages2.html weekly study series)
    hebrews_spec: list[tuple[str, list[str]]] = [
        ("Hebrews 2:13-14", ["message1462"]),
        ("Hebrews 3:1-6", ["message1480"]),
        ("Hebrews 3:7-11", ["message1493"]),
        ("Hebrews 3:6 & 4:1", ["message1504"]),
        ("Hebrews 6:13-20", ["message1566"]),
        ("Hebrews 7:1-10", ["message1571"]),
        ("Hebrews 7:11-17", ["message1663"]),
        ("Hebrews 7:18-28", ["message1669"]),
        ("Hebrews 8:1-6", ["message1679"]),
        ("Hebrews 8:7-13", ["message1693"]),
        ("Hebrews 9:1-14", ["message1866"]),
        ("Hebrews 9:11-22", ["message1911"]),
        ("Hebrews 10:1-18", ["message2045"]),
        ("Hebrews 11:1-12", ["message2077"]),
        ("Hebrews 11:13-28", ["message2111"]),
        ("Hebrews 11:29-40", ["message2121"]),
        ("Hebrews 12:14-29", ["message2200"]),
        ("Hebrews 13:1-14", ["message2210"]),
    ]
    for idx, (part, q_ids) in enumerate(hebrews_spec, start=1):
        txt, dt, url = merge_texts(msgs, q_ids)
        if txt:
            items.append(
                make_item(
                    f"BS-HEB-{idx:02d}-Q",
                    "hebrews",
                    "Hebrews Study",
                    part,
                    idx,
                    "questions",
                    f"{part} - Discussion Questions",
                    txt,
                    dt,
                    url,
                )
            )

    # 3. SCRIPTURE ENGAGEMENT (book -> parts -> item_type)
    se_spec: list[tuple[str, str, str, list[str]]] = [
        # 1 Peter (Mar 2025)
        ("1 Peter", "Intro: Background", "summary", ["message2400"]),
        ("1 Peter", "1 Peter 1:3-12", "summary", ["message2409"]),
        ("1 Peter", "1 Peter 1:13-25", "summary", ["message2414"]),
        ("1 Peter", "1 Peter 2:1-12", "summary", ["message2416"]),
        ("1 Peter", "1 Peter 2:12-25", "summary", ["message2418"]),
        ("1 Peter", "1 Peter 3:1-7", "summary", ["message2419"]),
        # Galatians (Nov-Dec 2025, text only - audio excluded)
        ("Galatians", "Day 1: Intro & 1:1-10", "summary", ["message2597", "message2598"]),
        ("Galatians", "Day 2: Gal 1:11-2:10", "summary", ["message2604", "message2605"]),
        ("Galatians", "Day 3: Gal 2:11-21", "summary", ["message2610"]),
        ("Galatians", "Day 4: Gal 3:1-14", "summary", ["message2613", "message2614"]),
        ("Galatians", "Day 5: Gal 3:15-29", "summary", ["message2617", "message2618"]),
        ("Galatians", "Day 6: Gal 4:1-20", "summary", ["message2621", "message2622"]),
        ("Galatians", "Day 7: Gal 4:21-31", "summary", ["message2625"]),
        ("Galatians", "Day 8: Gal 5:1-12", "summary", ["message2630"]),
        ("Galatians", "Day 9: Gal 5:13-26", "summary", ["message2633"]),
        ("Galatians", "Day 10: Gal 6", "summary", ["message2639"]),
        # 2 Peter (Apr-May 2026)
        ("2 Peter", "Intro & Background", "summary", ["message2833"]),
        ("2 Peter", "Day 1: 2 Peter 1:1-11", "questions", ["message2834"]),
        ("2 Peter", "Day 1: 2 Peter 1:1-11", "summary", ["message2837"]),
        ("2 Peter", "Day 2: 2 Peter 1:12-21", "summary", ["message2840"]),
        ("2 Peter", "Day 3: 2 Peter 2", "summary", ["message2844"]),
        ("2 Peter", "Day 4: 2 Peter 3", "summary", ["message2847"]),
        # Joel (Dec 2026)
        ("Joel", "Day 1: Intro to Joel", "summary", ["message3093"]),
        ("Joel", "Joel Chapter 1", "summary", ["message3095"]),
        ("Joel", "Joel 2:1-17", "summary", ["message3100"]),
        # Colossians (Nov 2024)
        ("Colossians", "Intro & Background", "summary", ["message2108", "message2109"]),
        ("Colossians", "Colossians 1:15-23", "summary", ["message2112"]),
        ("Colossians", "Colossians 1:24-28", "summary", ["message2113"]),
        ("Colossians", "Colossians 2:1-5", "summary", ["message2115"]),
        ("Colossians", "Colossians 2:6-23", "summary", ["message2116"]),
        ("Colossians", "Colossians 3:1-17", "summary", ["message2120"]),
        ("Colossians", "Colossians 4:2-6", "summary", ["message2122"]),
        ("Colossians", "Colossians 4:7-18", "summary", ["message2125"]),
        # Philippians Joy Series (Aug-Sep 2023)
        ("Philippians (Joy Series)", "Part 1: Joy's Riches (3:1-11)", "study", ["message1255"]),
        ("Philippians (Joy Series)", "Part 2: Joy's Passion (3:11)", "study", ["message1256"]),
        ("Philippians (Joy Series)", "Part 3: Joy's Ultimate Goal (3:12-14)", "study", ["message1257"]),
        ("Philippians (Joy Series)", "Part 4: Joy's Determination (3:15-21)", "study", ["message1260"]),
        ("Philippians (Joy Series)", "Part 5: Joy's Unity (4:1-3)", "study", ["message1261"]),
        ("Philippians (Joy Series)", "Part 6: Joy's Thankfulness (4:4-23)", "study", ["message1262"]),
        # Ruth (Jul 2025)
        ("Ruth", "Ruth 1:16-22", "questions", ["message2542"]),
        # Holiday & Outreach Series
        ("Christmas Devotional (2023)", "Day 1", "study", ["message1530"]),
        ("Christmas Devotional (2023)", "Day 2", "study", ["message1538"]),
        ("Christmas Devotional (2023)", "Day 4", "study", ["message1544"]),
        ("Christmas Devotional (2023)", "Day 5", "study", ["message1546"]),
        ("Christmas Devotional (2023)", "Day 6", "study", ["message1549"]),
        ("Christmas Devotional (2023)", "Day 7", "study", ["message1552"]),
        ("Christmas Devotional (2023)", "Day 8", "study", ["message1554"]),
        ("Christmas Devotional (2023)", "Day 9", "study", ["message1556"]),
        ("Christmas Devotional (2023)", "Day 10", "study", ["message1559"]),
        ("Easter 16-Day Series (2024)", "Day 1 (Amharic)", "study", ["message1724"]),
        ("Easter 16-Day Series (2024)", "Day 1 (English)", "study", ["message1731"]),
        ("Easter 16-Day Series (2024)", "Day 2", "study", ["message1736"]),
        ("Easter 16-Day Series (2024)", "Day 3", "study", ["message1749"]),
        ("Easter 16-Day Series (2024)", "Day 4", "study", ["message1753"]),
        ("Easter 16-Day Series (2024)", "Day 5", "study", ["message1765"]),
        ("Easter 16-Day Series (2024)", "Day 6", "study", ["message1770"]),
        ("Easter 16-Day Series (2024)", "Day 7", "study", ["message1846"]),
        ("Easter 16-Day Series (2024)", "Day 8", "study", ["message1854"]),
        ("Easter 16-Day Series (2024)", "Day 9", "study", ["message1860"]),
        ("Easter 16-Day Series (2024)", "Day 10", "study", ["message1868"]),
        ("Easter 16-Day Series (2024)", "Day 11", "study", ["message1873"]),
        ("Easter 16-Day Series (2024)", "Day 12", "study", ["message1878"]),
        ("Easter 16-Day Series (2024)", "Day 13", "study", ["message1883"]),
        ("Easter 16-Day Series (2024)", "Day 14", "study", ["message1888"]),
        ("Easter 16-Day Series (2024)", "Day 15", "study", ["message1893"]),
        ("Easter 16-Day Series (2024)", "Day 16", "study", ["message1897"]),
        ("Outreach Devotionals (2024-25)", "Nov 2024 - Day 1", "study", ["message2130"]),
        ("Outreach Devotionals (2024-25)", "Nov 2024 - Day 2", "study", ["message2132"]),
        ("Outreach Devotionals (2024-25)", "Nov 2024 - Day 3", "study", ["message2134"]),
        ("Outreach Devotionals (2024-25)", "Nov 2024 - Day 4", "study", ["message2136"]),
        ("Outreach Devotionals (2024-25)", "Nov 2024 - Day 5", "study", ["message2135"]),
        ("Outreach Devotionals (2024-25)", "Mar 2025 - Day 2", "study", ["message2390"]),
        ("Outreach Devotionals (2024-25)", "Mar 2025 - Day 3", "study", ["message2394"]),
        ("Outreach Devotionals (2024-25)", "Mar 2025 - Day 5", "study", ["message2399"]),
    ]
    series_part_orders: dict[tuple[str, str], int] = {}
    series_counters: dict[str, int] = {}
    for idx, (series, part, itype, m_ids) in enumerate(se_spec, start=1):
        txt, dt, url = merge_texts(msgs, m_ids)
        if not txt:
            continue
        key = (series, part)
        if key not in series_part_orders:
            series_counters[series] = series_counters.get(series, 0) + 1
            series_part_orders[key] = series_counters[series]
        order = series_part_orders[key]
        type_suffix = "Q" if itype == "questions" else ("S" if itype == "summary" else "T")
        items.append(
            make_item(
                f"BS-SE-{idx:03d}-{type_suffix}",
                "scripture",
                series,
                part,
                order,
                itype,
                f"{series} - {part}",
                txt,
                dt,
                url,
            )
        )

    # 4. BLOGS & DOCTRINE ARTICLES
    blogs_spec: list[tuple[str, str, str, list[str]]] = [
        # Fellowship Blogs (2025-2026)
        ("Fellowship Blogs", "Faith and Works (እምነትና ስራ)", "article", ["message2455"]),
        ("Fellowship Blogs", "Culture and Christianity (ባህልና ክርስትና)", "summary", ["message2551"]),
        ("Fellowship Blogs", "Agape Love (የእግዚአብሔር ፍቅር)", "questions", ["message2870"]),
        ("Fellowship Blogs", "Pain & Relief Beneath the Cross", "article", ["message3081"]),
        ("Fellowship Blogs", "What Does It Mean That God Is Light?", "article", ["message1263"]),
        # Doctrine & Apologetics (2024-2025)
        ("Doctrine & Apologetics", "1. The Bible (መጽሐፍ ቅዱስ)", "article", ["message2009"]),
        ("Doctrine & Apologetics", "2. Biblical Canon (ቀኖና)", "article", ["message2011"]),
        ("Doctrine & Apologetics", "3. Why 66 Books? (ለምን 66 ሆነ?)", "article", ["message2012"]),
        ("Doctrine & Apologetics", "4. Why We Trust the Bible", "article", ["message2013"]),
        ("Doctrine & Apologetics", "5. Trinity Part 1: Intro", "article", ["message2014", "message2015"]),
        ("Doctrine & Apologetics", "6. Trinity Part 2: In Old Testament", "article", ["message2018", "message2019"]),
        ("Doctrine & Apologetics", "7. Trinity Part 3: In New Testament", "article", ["message2020", "message2021"]),
        ("Doctrine & Apologetics", "8. Trinity Part 4: Three Persons", "article", ["message2023", "message2024"]),
        ("Doctrine & Apologetics", "9. Doctrine of Trinity (2025) Pt 1", "article", ["message2246"]),
        ("Doctrine & Apologetics", "10. Doctrine of Trinity (2025) Pt 2", "article", ["message2247"]),
        ("Doctrine & Apologetics", "11. Doctrine of Trinity (2025) Pt 3", "article", ["message2311"]),
        ("Doctrine & Apologetics", "12. Doctrine of Trinity (2025) Pt 4", "article", ["message2316"]),
        ("Doctrine & Apologetics", "13. 5 Solas: Reformation & Intro", "article", ["message2025"]),
        ("Doctrine & Apologetics", "14. 5 Solas: Overview (5ቱ ብቻዎች)", "article", ["message2026"]),
        ("Doctrine & Apologetics", "15. Solus Christus (በክርስቶስ ብቻ)", "article", ["message2027"]),
        ("Doctrine & Apologetics", "16. Sola Fide (በእምነት ብቻ)", "article", ["message2028"]),
        ("Doctrine & Apologetics", "17. Sola Gratia (በጸጋ ብቻ)", "article", ["message2029"]),
        ("Doctrine & Apologetics", "18. Sola Scriptura (Digital 2025)", "article", ["message2530"]),
        ("Doctrine & Apologetics", "19. Sola Fide (Digital 2025)", "article", ["message2531"]),
        ("Doctrine & Apologetics", "20. Sola Gratia (Digital 2025)", "article", ["message2532"]),
        ("Doctrine & Apologetics", "21. Heresies Intro (ኑፍቄ)", "article", ["message2032", "message2033"]),
        ("Doctrine & Apologetics", "22. Early Church Heresies (First 500 yrs)", "article", ["message2034"]),
        ("Doctrine & Apologetics", "23. Mormonism Apologetics", "article", ["message2035"]),
        # Foundational Teachings (2020-2023, curated & deduped)
        ("Foundational Teachings", "By Grace Alone (በጸጋ ብቻ)", "article", ["message2"]),
        ("Foundational Teachings", "The Call of Love (የፍቅር ጥሪ)", "article", ["message45"]),
        ("Foundational Teachings", "Elders & Youth in Church", "article", ["message48"]),
        ("Foundational Teachings", "10 Amazing Bible Facts", "article", ["message215"]),
        ("Foundational Teachings", "Christ in the Old Testament", "article", ["message216"]),
        ("Foundational Teachings", "Christ in the Old Covenant", "article", ["message327"]),
        ("Foundational Teachings", "Be Filled with Word & Spirit", "article", ["message330", "message332", "message341"]),
        ("Foundational Teachings", "Priesthood of the Saints", "article", ["message554"]),
        ("Foundational Teachings", "Creed of Constantinople (381 AD)", "article", ["message617"]),
        ("Foundational Teachings", "Identity of Humanity (የሰው ማንነት)", "article", ["message619"]),
        ("Foundational Teachings", "Water Baptism (የውሃ ጥምቀት)", "article", ["message632"]),
        ("Foundational Teachings", "Jesus, Son of God (Christology)", "article", ["message744"]),
        ("Foundational Teachings", "Rapture & Second Coming", "article", ["message762"]),
        ("Foundational Teachings", "Why We Trust the Bible (Evidence)", "article", ["message764", "message765"]),
        ("Foundational Teachings", "Trinity in Believers & Believers in Trinity", "article", ["message777"]),
        ("Foundational Teachings", "The Four Spiritual Laws", "article", ["message811"]),
        ("Foundational Teachings", "Baptism in Whose Name?", "article", ["message827"]),
        ("Foundational Teachings", "Who Are the 10 Virgins?", "article", ["message837"]),
        ("Foundational Teachings", "Intercession of Christ & Holy Spirit", "article", ["message847"]),
        ("Foundational Teachings", "Christ Our True Tabernacle", "article", ["message875"]),
        ("Foundational Teachings", "The Bronze Serpent (Numbers 21)", "article", ["message921"]),
        ("Foundational Teachings", "The 5 Types of Judgment", "article", ["message1023"]),
        ("Foundational Teachings", "The Amazing Bible", "article", ["message1030"]),
        ("Foundational Teachings", "Guard Against False Teaching", "article", ["message1032"]),
        ("Foundational Teachings", "New Covenant Repentance", "article", ["message1038"]),
        ("Foundational Teachings", "Revelation 12 Woman Explained", "article", ["message1050"]),
        ("Foundational Teachings", "True Faith Produces Works", "article", ["message1082"]),
        ("Foundational Teachings", "When Feet Slip (Psalm 73)", "article", ["message1100"]),
        ("Foundational Teachings", "A Christian Servant (2 Tim 2:24)", "article", ["message1460"]),
        ("Foundational Teachings", "The Time of Prayer", "article", ["message1497"]),
    ]
    blog_counters: dict[str, int] = {}
    seen_hashes: set[str] = set()
    for idx, (series, title, itype, m_ids) in enumerate(blogs_spec, start=1):
        txt, dt, url = merge_texts(msgs, m_ids)
        if not txt:
            continue
        sig = hashlib.md5(txt[:250].encode("utf-8")).hexdigest()
        if sig in seen_hashes:
            continue
        seen_hashes.add(sig)
        blog_counters[series] = blog_counters.get(series, 0) + 1
        items.append(
            make_item(
                f"BS-BLG-{idx:03d}",
                "blogs",
                series,
                title,
                blog_counters[series],
                itype,
                title,
                txt,
                dt,
                url,
            )
        )

    return items


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python3 scripts/extract_bs_resources.py <telegram_export_dir>")
        sys.exit(1)

    export_dir = Path(sys.argv[1]).expanduser().resolve()
    out_path = Path(__file__).resolve().parents[1] / "data" / "bs_resources.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    items = extract_all(export_dir)
    out_path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")

    by_sec: dict[str, int] = {}
    for it in items:
        by_sec[it["section"]] = by_sec.get(it["section"], 0) + 1
    print(f"Wrote {len(items)} BS resources to {out_path}")
    for sec, cnt in by_sec.items():
        print(f"  - {sec}: {cnt}")


if __name__ == "__main__":
    main()
