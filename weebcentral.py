"""Manga downloader core — importable version of manga-dl.py.

Exposes download_series(url, output, chapters=None, log=print, stop=None) so
the Flask wrapper can run it in a background thread and stream progress.
"""
import json
import os
import re
import sys
import time
import zipfile
from pathlib import Path
from urllib.parse import urlparse
from xml.sax.saxutils import escape

import requests
from bs4 import BeautifulSoup

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
BASE = "https://weebcentral.com"
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": BASE + "/",
}

STATUS_MAP = {
    "ongoing": 1, "releasing": 1, "publishing": 1,
    "complete": 2, "completed": 2,
    "licensed": 3,
    "hiatus": 6, "on hiatus": 6,
    "cancelled": 5, "canceled": 5, "discontinued": 5,
}

session = requests.Session()
session.headers.update(HEADERS)


class Cancelled(Exception):
    pass


def get(url, **kw):
    r = session.get(url, timeout=30, **kw)
    r.raise_for_status()
    return r


def parse_series_url(url):
    parts = urlparse(url).path.strip("/").split("/")
    if len(parts) < 2 or parts[0] != "series":
        raise ValueError(f"Not a Weeb Central series URL: {url}")
    series_id = parts[1]
    name = parts[2] if len(parts) > 2 else series_id
    return series_id, name


def get_series_soup(series_id):
    page = get(f"{BASE}/series/{series_id}").text
    return BeautifulSoup(page, "html.parser")


def fetch_series_meta(series_id, soup):
    meta = {"title": None, "author": None, "genre": [], "status": 0,
            "description": None, "cover_url": None}

    og_title = soup.find("meta", property="og:title")
    if og_title and og_title.get("content"):
        meta["title"] = re.sub(r"\s*\|\s*Weeb Central\s*$", "", og_title["content"]).strip()

    og_img = soup.find("meta", property="og:image")
    if og_img and og_img.get("content"):
        meta["cover_url"] = og_img["content"]

    labelled = "\n".join(li.get_text(" ", strip=True) for li in soup.find_all("li"))
    m = re.search(r"Author\(s\):\s*(.+)", labelled)
    if m:
        meta["author"] = re.sub(r"\s*,\s*", ", ", m.group(1)).strip()
    m = re.search(r"Tags?\(s\):\s*(.+)", labelled)
    if m:
        meta["genre"] = [g.strip() for g in m.group(1).split(",") if g.strip()]
    m = re.search(r"Status:\s*([A-Za-z ]+)", labelled)
    if m:
        meta["status"] = STATUS_MAP.get(m.group(1).strip().lower(), 0)

    for el in soup.find_all(["strong", "h2", "h3"]):
        if el.get_text(strip=True) == "Description":
            txt = re.sub(r"^Description\s*", "", el.parent.get_text(" ", strip=True)).strip()
            meta["description"] = txt or None
            break

    return meta


def write_series_metadata(out_dir, meta, log):
    details_path = out_dir / "details.json"
    if not details_path.exists():
        data = {
            "title": meta["title"],
            "author": meta["author"],
            "description": meta["description"],
            "genre": meta["genre"],
            "status": meta["status"],
        }
        data = {k: v for k, v in data.items() if v not in (None, [], "")}
        details_path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        log("  wrote details.json")

    cover_path = out_dir / "cover.jpg"
    if not cover_path.exists() and meta.get("cover_url"):
        try:
            r = session.get(meta["cover_url"], timeout=60,
                            headers={**HEADERS, "Referer": BASE + "/"})
            r.raise_for_status()
            cover_path.write_bytes(r.content)
            log("  wrote cover.jpg")
        except Exception as e:
            log(f"  cover download failed: {e}")


def chapter_number(text, series_title=None):
    """Extract a chapter number, rejecting links for a differently named series.

    Weeb Central occasionally mixes separately named releases into one chapter
    list (for example, ``Dragon Ball`` and ``Dragon Ball Z``).  Those releases
    restart their numbering, so treating both as one list makes the first one
    downloaded occupy the other's filename.
    """
    text = " ".join(text.split())
    if series_title:
        title_match = re.match(rf"^{re.escape(series_title)}\s+(.+)$", text, re.I)
        if title_match:
            remainder = title_match.group(1)
            match = re.match(r"(?:(?:Chapter|Ch\.?)\s*)?([\d.]+)(?:\s|$)", remainder, re.I)
            return float(match.group(1)) if match else None

    match = re.search(r"(?:Chapter|Ch\.?)\s*([\d.]+)", text, re.I)
    if not match:
        match = re.search(r"([\d.]+)", text)
    return float(match.group(1)) if match else None


def fetch_chapters(series_id, soup):
    full_list_html = None
    for el in soup.find_all(attrs={"hx-get": True}):
        hx = el.get("hx-get", "")
        if "full-chapter-list" in hx:
            url = hx if hx.startswith("http") else BASE + hx
            time.sleep(0.5)
            full_list_html = get(url, headers={**HEADERS, "Referer": f"{BASE}/series/{series_id}"}).text
            break

    target = BeautifulSoup(full_list_html, "html.parser") if full_list_html else soup

    meta = fetch_series_meta(series_id, soup)
    series_title = meta.get("title")
    chapters = []
    seen = set()
    for a in target.find_all("a", href=re.compile(r"/chapters/[A-Z0-9]+")):
        href = a["href"]
        m_id = re.search(r"/chapters/([A-Z0-9]+)", href)
        if not m_id:
            continue
        chap_id = m_id.group(1)
        if chap_id in seen:
            continue
        seen.add(chap_id)
        num = chapter_number(a.get_text(" ", strip=True), series_title)
        if num is None:
            continue
        chapters.append((num, chap_id))

    chapters.sort(key=lambda x: x[0])
    return chapters


def fetch_image_urls(chapter_id):
    url = f"{BASE}/chapters/{chapter_id}/images?is_prev=False&current_page=1&reading_style=long_strip"
    html = get(url, headers={**HEADERS, "Referer": f"{BASE}/chapters/{chapter_id}"}).text
    soup = BeautifulSoup(html, "html.parser")
    urls = []
    for img in soup.find_all("img"):
        src = img.get("src")
        if src and src.startswith("http"):
            urls.append(src)
    return urls


def chapter_parts(num):
    whole = int(num)
    if num == whole:
        return f"Chapter {whole:03d}.cbz", f"Chapter {whole:03d}", str(whole)
    frac = str(num).split(".")[1]
    return (f"Chapter {whole:03d}.{frac}.cbz",
            f"Chapter {whole:03d}.{frac}",
            f"{whole}.{frac}")


def comicinfo_xml(series_title, number, title):
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<ComicInfo xmlns:xsd="http://www.w3.org/2001/XMLSchema" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n'
        f'  <Title>{escape(title)}</Title>\n'
        f'  <Series>{escape(series_title)}</Series>\n'
        f'  <Number>{escape(number)}</Number>\n'
        '</ComicInfo>\n'
    )


def has_comicinfo(path):
    with zipfile.ZipFile(path) as zf:
        return any(n.lower().endswith("comicinfo.xml") for n in zf.namelist())


def add_comicinfo(path, series_title, number, title):
    tmp = str(path) + ".tmp"
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w") as zout:
        for item in zin.infolist():
            if item.filename.lower().endswith("comicinfo.xml"):
                continue
            zout.writestr(item, zin.read(item.filename), compress_type=item.compress_type)
        zout.writestr("ComicInfo.xml", comicinfo_xml(series_title, number, title),
                      compress_type=zipfile.ZIP_STORED)
    os.replace(tmp, path)


def legacy_paths(out_dir, num):
    whole = int(num)
    names = [f"Chapter_{whole:03d}.cbz"]
    if num != whole:
        names.append(f"Chapter_{whole:03d}_{str(num).split('.')[1]}.cbz")
    return [out_dir / n for n in names]


def download_chapter(num, chapter_id, out_path, series_title, title, number, stop=None):
    img_urls = fetch_image_urls(chapter_id)
    if not img_urls:
        raise RuntimeError(f"No images found for chapter {num}")

    tmp_path = out_path.with_suffix(".cbz.tmp")
    try:
        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_STORED) as zf:
            for i, url in enumerate(img_urls, 1):
                if stop and stop():
                    raise Cancelled()
                r = session.get(url, timeout=60, headers={**HEADERS, "Referer": BASE + "/"})
                r.raise_for_status()
                data = r.content
                ext = Path(urlparse(url).path).suffix or ".jpg"
                zf.writestr(f"{i:03d}{ext}", data)
                time.sleep(0.2)
            zf.writestr("ComicInfo.xml", comicinfo_xml(series_title, number, title))
        tmp_path.rename(out_path)
    except BaseException:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except Exception:
                pass
        raise
    return len(img_urls)


def parse_range(spec, chapters):
    if not spec:
        return chapters
    nums = set()
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            a, b = float(a), float(b)
            for n, cid in chapters:
                if a <= n <= b:
                    nums.add(n)
        else:
            nums.add(float(part))
    return [(n, cid) for n, cid in chapters if n in nums]


def download_series(url, output, chapters=None, log=print, stop=None):
    """Download a Weeb Central series.

    log(str) is called for each progress line.
    stop() -> bool is polled for cancellation.
    Returns the series directory path.
    """
    series_id, series_name = parse_series_url(url)
    out_dir = Path(output) / series_name
    out_dir.mkdir(parents=True, exist_ok=True)

    log(f"Fetching series page for {series_name}...")
    soup = get_series_soup(series_id)
    meta = fetch_series_meta(series_id, soup)
    series_title = meta["title"] or series_name.replace("-", " ")
    write_series_metadata(out_dir, meta, log)

    all_chapters = fetch_chapters(series_id, soup)
    log(f"Found {len(all_chapters)} chapters")
    if not all_chapters:
        raise RuntimeError(f"No chapters found. The series URL may be dead or renamed: {url}")

    selected = parse_range(chapters, all_chapters)
    log(f"Downloading {len(selected)} chapter(s)")

    for num, cid in selected:
        if stop and stop():
            log("Cancelled.")
            return out_dir
        fname, title, number = chapter_parts(num)
        out_path = out_dir / fname

        if not out_path.exists():
            for legacy in legacy_paths(out_dir, num):
                if legacy.exists():
                    legacy.rename(out_path)
                    log(f"  renamed {legacy.name} -> {fname}")
                    break

        if out_path.exists():
            if has_comicinfo(out_path):
                log(f"  skip {fname} (exists)")
            else:
                add_comicinfo(out_path, series_title, number, title)
                log(f"  enriched {fname} (added ComicInfo.xml)")
            continue

        log(f"  -> {fname}")
        try:
            n = download_chapter(num, cid, out_path, series_title, title, number, stop=stop)
            log(f"     {n} pages")
        except Cancelled:
            log("Cancelled.")
            return out_dir
        except Exception as e:
            log(f"     ERROR: {e}")
        time.sleep(1.0)

    log("Done.")
    return out_dir
