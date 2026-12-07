import base64
from concurrent.futures import ThreadPoolExecutor
import logging
import os
import re
import time
from urllib.parse import quote, unquote, urljoin

import requests
from bs4 import BeautifulSoup
from flask import Flask, Response, redirect, render_template, request

# ================= LOGGING SETUP =================
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger(__name__)

app = Flask(__name__)

# ================= RTDB REST SETUP =================
RTDB_URL = "https://movies-d584a-default-rtdb.firebaseio.com"
RTDB_SECRET = "rs9zuVo5ndVNnyWjmgExnaCEbt91uLU56CKPvgF5"
RTDB_PATH = "/saved_cinevood.json"

# ⚡ Persistent Session for Firebase
rtdb_session = requests.Session()


# ================= B64 HELPERS =================
def safe_b64decode(data):
    try:
        if not data:
            return None
        missing_padding = len(data) % 4
        if missing_padding:
            data += "=" * (4 - missing_padding)
        return base64.urlsafe_b64decode(data).decode("utf-8")
    except Exception:
        return None


def safe_b64encode(data):
    return base64.urlsafe_b64encode(data.encode()).decode()


def external_base_url():
    """Absolute base URL matching how the client reached us.

    Locally that's http://127.0.0.1:10000, behind Vercel/nginx it's https://...
    (X-Forwarded-* headers cover reverse-proxy deployments).
    """
    scheme = request.headers.get("X-Forwarded-Proto", request.scheme)
    scheme = scheme.split(",")[0].strip() or "http"
    host = request.headers.get("X-Forwarded-Host", request.host)
    host = host.split(",")[0].strip() or request.host
    return f"{scheme}://{host}"


# ================= RTDB FUNCTIONS =================
def _key(title):
    return safe_b64encode(title)


def _rtdb_get():
    try:
        r = rtdb_session.get(
            RTDB_URL + RTDB_PATH, params={"auth": RTDB_SECRET}, timeout=10
        )
        return r.json() if r.status_code == 200 else None
    except Exception as e:
        logger.error(f"RTDB Get Error: {e}")
        return None


def _rtdb_patch(payload):
    try:
        r = rtdb_session.patch(
            RTDB_URL + RTDB_PATH,
            params={"auth": RTDB_SECRET},
            json=payload,
            timeout=10,
        )
        return r.status_code == 200
    except Exception as e:
        logger.error(f"RTDB Patch Error: {e}")
        return False


def _rtdb_delete(key):
    try:
        r = rtdb_session.delete(
            f"{RTDB_URL}/saved_cinevood/{key}.json",
            params={"auth": RTDB_SECRET},
            timeout=10,
        )
        return r.status_code == 200
    except Exception as e:
        logger.error(f"RTDB Delete Error: {e}")
        return False


# ================= CINEVOOD SCRAPER CONFIG =================
BASE_URL = "https://new3.cinevood.plus"

# ==========================================================
# 🔴 यहाँ अपनी नई कुकी पेस्ट करें (जब भी एक्सपायर हो)
# ==========================================================
HARDCODED_COOKIE = "cf_clearance=Cnqsa_V6eWJ0Suoyas7RGOx7gto0urCfS0pNqlM3ftl286A1REQCPjxoZdH7qyz9pqGQ_TZaEf37XGLO-Z44tgd8GK3BIANvrlzVLZEhi3gSpPWR4dpkM-13hVnzKF7HqW_EtlW1I_i9Rd0uy0F4fYhZ2mtp7sAWvbjvrQ8caEoU_xA0hOfxEDDXKVVNDeg9Ij6T3kAvqJ-9kzr-V88LqUwyNtElotJJ7IlEkxj0W7kAJ9eBM4Dh_tMTaFepJvEFN2acGsePzYWmTQ1OSU8bM0e8DCDth46vdFROLObS7kA7vY7nwgMAp3gM8h-HJOZTfbevkNeLdbXZUUrKkDDTOY2p5G-44kjM3QK9WTu0sA-xyJBIw5TgsW4l7TSG3p6qyyhVLpXjS12icS9_GsXd1IjYJHiMHuXniq1BFo8yDnUImaa7ALICG9hW2CNueqaai6e1-y-wqVWl7FA; xda=sda; _ga=GA1.1.1744421820.1796480260; _ga_MYK9EPW4V1=GS2.1.s1796480259$o1$g0$t1796480513$j60$l0$h0"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}

CINEVOOD_HEADERS = {
    'User-Agent': "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/139.0.0.0 Mobile Safari/537.36",
    'Accept': "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
    'sec-ch-ua': "\"Chromium\";v=\"139\", \"Not;A=Brand\";v=\"99\"",
    'sec-ch-ua-mobile': "?1",
    'sec-ch-ua-full-version': "\"139.0.7339.0\"",
    'sec-ch-ua-platform': "\"Android\"",
    'sec-ch-ua-model': "\"SM-S928B\"",
    'upgrade-insecure-requests': "1",
    'sec-fetch-site': "none",
    'sec-fetch-mode': "navigate",
    'sec-fetch-dest': "document",
    'accept-language': "en-IN,en-GB;q=0.9,en-US;q=0.8,en;q=0.7",
}

DIRECT_TIMEOUT = 8
SAVED_DURATION = 3 * 24 * 60 * 60

session = requests.Session()
session.headers.update(HEADERS)

HUBCLOUD_URL_RE = re.compile(r"hubcloud\.[a-z.]+/drive/([A-Za-z0-9_]+)", re.I)
OXXFILE_URL_RE = re.compile(r"oxxfile\.[a-z.]+/s/([A-Za-z0-9]+)", re.I)

# ================= HDHUB HUBCLOUD REGEX (copied) =================
REGEX_GAME_DRIVE = re.compile(
    r"https?://(?:pixeldra\.in|pixeldrain\.(?:com|net|dev|eu\.cc))/(?:u|api/file|l)/([a-zA-Z0-9]+)"
)
# Any PixelDrain form (incl. cdnNN.pixeldrain.eu.cc/u/<id>) -> file ID
PIXELDRAIN_ID_RE = re.compile(
    r"pixeldrain\.(?:com|net|dev|eu\.cc)/(?:u/|api/file/|l/)?([a-zA-Z0-9]+)", re.I
)
REGEX_R2 = re.compile(r'https?://[^\s"\'<>]+\.r2\.cloudflarestorage\.com/[^\s"\'<>]+')

_PAGE_CACHE = {}
#_FINAL_LINK_CACHE = {}
CACHE_TTL = 3600  # 1 hour in-memory cache

m3u_cache = {"items": None, "expiry": 0}


# ================= CINEVOOD HELPERS =================
def parse_html(html_text):
    try:
        return BeautifulSoup(html_text, "lxml")
    except Exception:
        return BeautifulSoup(html_text, "html.parser")


def is_challenge(text):
    low = (text or "").lower()
    return "just a moment" in low or "challenge-platform" in low


def direct_get(url, referer=None):
    headers = dict(HEADERS)
    if referer:
        headers["Referer"] = referer
    return session.get(url, headers=headers, timeout=DIRECT_TIMEOUT)


def head_ok(url):
    try:
        return session.head(url, headers=HEADERS, timeout=5).status_code == 200
    except Exception:
        return False


def get_cookie_from_request():
    # Cookie is hardcoded (same as cinevood.py)
    return HARDCODED_COOKIE


def fetch_cinevood_page(url, cookie_string):
    if not cookie_string:
        return None, "Cookie Missing! कोड में HARDCODED_COOKIE अपडेट करें।"

    now = time.time()
    hit = _PAGE_CACHE.get(url)
    if hit and now - hit[0] < 600:
        return hit[1], None

    headers = CINEVOOD_HEADERS.copy()
    headers["Cookie"] = cookie_string

    try:
        r = requests.get(url, headers=headers, timeout=10)
        if r.status_code == 200:
            _PAGE_CACHE[url] = (now, r.text)
            return r.text, None
        elif r.status_code == 403:
            return None, "403 Forbidden: कुकी एक्सपायर हो गई है। कोड में HARDCODED_COOKIE अपडेट करें।"
        else:
            return None, f"HTTP Error: {r.status_code}"
    except Exception as e:
        return None, f"Request failed: {e}"


# ================= SEARCH & PARSING =================
def get_home_movies():
    try:
        resp = direct_get(BASE_URL)
        if resp.status_code != 200:
            return []
    except Exception:
        return []
    soup = parse_html(resp.text)
    movies, seen = [], set()
    for h2 in soup.find_all("h2", class_=re.compile(r"front-view-title")):
        a = h2.find("a", href=True)
        if not a:
            continue
        url = urljoin(BASE_URL, a["href"])
        title = a.get_text(" ", strip=True)
        if not url.startswith(BASE_URL) or url in seen or len(title) < 3:
            continue
        seen.add(url)
        movies.append({"title": title, "url": url})
    return movies


def search_movies(query, page=1):
    try:
        u = f"{BASE_URL}/search.php?q={quote(query.strip())}&page={page}"
        r = direct_get(u, referer=f"{BASE_URL}/search.html")
        if r.status_code == 200:
            data = r.json()
            out, seen = [], set()
            for hit in data.get("hits") or []:
                doc = hit.get("document") or {}
                title = (doc.get("post_title") or "").strip()
                link = (doc.get("permalink") or "").strip()
                if not title or not link:
                    continue
                url = link if link.startswith("http") else urljoin(BASE_URL, link)
                if url in seen:
                    continue
                seen.add(url)
                title = re.sub(r"\s*CineVood\s*$", "", title, flags=re.I).strip()
                out.append({"title": title, "url": url})
            return out
    except Exception:
        pass
    q = query.lower()
    return [m for m in get_home_movies() if q in m["title"].lower()]


def quality_value(label):
    if "2160" in label or "4k" in label.lower():
        return 2160
    if "1080" in label:
        return 1080
    if "720" in label:
        return 720
    if "480" in label:
        return 480
    return 0


def parse_download_entries(soup):
    entries, seen = [], set()

    def add(host, ident, href, q, size_gb, label):
        key = host + ":" + ident
        if ident and key not in seen:
            seen.add(key)
            entries.append(
                {
                    "host": host,
                    "id": ident,
                    "href": href,
                    "quality": q,
                    "size_gb": size_gb,
                    "label": label,
                }
            )

    for h6 in soup.find_all("h6"):
        heading = re.sub(r"\s+", " ", h6.get_text(" ", strip=True)).strip()
        is_watch = "watch online" in heading.lower()
        q = quality_value(heading)
        if is_watch or q == 0:
            continue
        sm = re.search(r"(\d+(?:\.\d+)?)\s*(GB|MB)", heading, re.I)
        if sm:
            size_gb = (
                float(sm.group(1)) / 1024
                if sm.group(2).upper() == "MB"
                else float(sm.group(1))
            )
        else:
            size_gb = 0.0
        sizepart = " [" + sm.group(0).replace(" ", "") + "]" if sm else ""
        qlabel = str(q) + "p"
        for a in h6.find_all_next(["h6", "a"]):
            if a.name == "h6":
                break
            href = (a.get("href") or "").strip()
            if not href:
                continue
            hm = HUBCLOUD_URL_RE.search(href)
            if hm:
                add("hubcloud", hm.group(1), href, q, size_gb, qlabel + sizepart + " HubCloud")
            elif "hubdrive" in href or "drivehub" in href:
                add("hubdrive", href, href, q, size_gb, qlabel + sizepart + " DriveHub")
            elif "oxxfile" in href.lower():
                om = OXXFILE_URL_RE.search(href)
                if om:
                    add("oxxfile", om.group(1), href, q, size_gb, qlabel + sizepart + " OxxFile")
    return entries


# ================= HUBCLOUD CHAIN (copied from hdhub app.py) =================
def convert_pixeldrain_to_direct(url):
    if not url:
        return None
    url = url.replace("&amp;", "&")
    match = REGEX_GAME_DRIVE.search(url)
    if match:
        file_id = match.group(1)
        direct_url = f"https://cdn.pixeldrain.eu.cc/{file_id}"
        logger.info(f"[🔄] Converted PixelDrain (GameDrive): {direct_url}")
        return direct_url
    return url


def process_hubcloud(hubcloud_url, allow_generator=False):
    try:
        resp = session.get(hubcloud_url, timeout=12)
        soup = BeautifulSoup(resp.text, "lxml")
        gen_btn = soup.find("a", id="download")
        if not gen_btn:
            for a in soup.find_all("a"):
                if (
                    "generate" in a.get_text().lower()
                    and "download" in a.get_text().lower()
                ):
                    gen_btn = a
                    break
        if not gen_btn or not gen_btn.get("href"):
            return None
        gen_url = urljoin(hubcloud_url, gen_btn["href"])
        gen_resp = session.get(gen_url, timeout=12)
        gen_html = gen_resp.text.replace("&amp;", "&")
        gen_soup = BeautifulSoup(gen_html, "lxml")

        # 1. Check FSL / S3 buttons
        s3_btn = gen_soup.find("a", id="s3")
        if s3_btn and s3_btn.get("href"):
            return s3_btn["href"]
        fsl_btn = gen_soup.find("a", id="fsl")
        if fsl_btn and fsl_btn.get("href"):
            return fsl_btn["href"]

        for a in gen_soup.find_all("a", href=True):
            text = a.get_text(strip=True).lower()
            if "fsl server" in text and "fslv2" not in text:
                if "http" in a["href"]:
                    return a["href"]

        # 2. Check Cloudflare R2 links
        all_r2_links = REGEX_R2.findall(gen_html)
        valid_r2 = [
            l
            for l in all_r2_links
            if "t3apac" not in l.lower() and "fslv2" not in l.lower()
        ]
        if valid_r2:
            return valid_r2[0]

        # 3. Check PixelDrain links (with fake ID 'negn6f' filter)
        pxl_btn = gen_soup.find("a", id="pxl-1")
        if pxl_btn:
            pxl_js_match = re.search(
                r"var pxl\s*=\s*['\"]([^'\"]+)['\"]", gen_html
            )
            if pxl_js_match and "negn6f" not in pxl_js_match.group(1):
                return convert_pixeldrain_to_direct(pxl_js_match.group(1))
            if pxl_btn.get("href") and "negn6f" not in pxl_btn.get("href"):
                return convert_pixeldrain_to_direct(pxl_btn.get("href"))

        for match in REGEX_GAME_DRIVE.finditer(gen_html):
            if match.group(1) != "negn6f":
                return convert_pixeldrain_to_direct(match.group(0))

        # 4. Old files: "Download [Server : 10Gbps]" -> redirect chain ends on a
        #    link-generator page that has the actual download button. Only useful
        #    in a browser (download mode), VLC cannot play it.
        if allow_generator:
            for a in gen_soup.find_all("a", href=True):
                if "10gbps" in a.get_text(" ", strip=True).lower():
                    try:
                        rr = session.get(a["href"], allow_redirects=True, timeout=15)
                        if rr.status_code == 200 and "text/html" in (
                            rr.headers.get("Content-Type") or ""
                        ):
                            logger.info("[HubCloud] Using 10Gbps link-generator page")
                            return rr.url
                    except Exception as e:
                        logger.error(f"10Gbps resolve error: {e}")

        # 5. Old files (>8 months) often have no FSL/R2/PixelDrain button.
        #    They expose a direct "Download File [3.67 GB]" CDN link instead
        #    (workers.dev). It supports Range requests, so VLC can seek.
        for a in gen_soup.find_all("a", href=True):
            txt = a.get_text(strip=True).lower()
            if txt.startswith("download file") and a["href"].startswith("http"):
                logger.info("[HubCloud] Using direct 'Download File' CDN link")
                return a["href"]

        return None
    except Exception as e:
        logger.error(f"HubCloud Error: {e}")
    return None


def resolve_hubcloud_final(hub_id, allow_generator=False):
    final = process_hubcloud(
        "https://hubcloud.mov/drive/" + hub_id, allow_generator=allow_generator
    )
    return final, ("HubCloud" if final else None)


def extract_hubcloud_from_oxxfile(oxxfile_url):
    """OxxFile page -> /api/s/<code>/hubcloud/ -> hubcloud.<tld>/drive/<id>.

    OxxFile is a Next.js SPA; the "HubCloud Download" button just opens
    https://<oxxfile-host>/api/s/<code>/hubcloud/ which 307-redirects to
    the HubCloud drive URL. No HTML parsing needed.
    """
    try:
        url = (oxxfile_url or "").strip()
        if url.startswith("//"):
            url = "https:" + url
        if not url.startswith("http"):
            url = "https://" + url
        m = OXXFILE_URL_RE.search(url)
        if not m:
            return None
        code = m.group(1)
        api_url = urljoin(url, f"/api/s/{code}/hubcloud/")
        r = session.get(api_url, allow_redirects=False, timeout=15)
        loc = (r.headers.get("Location") or "").strip()
        if not loc:
            # Some mirrors answer 308 first; follow once more.
            r = session.get(api_url, allow_redirects=True, timeout=15)
            loc = r.url if "hubcloud" in r.url.lower() else ""
        if loc.startswith("/"):
            loc = urljoin(url, loc)
        if "hubcloud" in loc.lower():
            logger.info(f"[OxxFile] {code} -> {loc}")
            return loc
        logger.warning(f"[OxxFile] No HubCloud redirect for {code} (status {r.status_code})")
    except Exception as e:
        logger.error(f"OxxFile Error: {e}")
    return None


# ================= 🚀 OPTIMIZED DOWNLOAD FUNCTION (With 6GB Limit) =================
def get_final_download_link(movie_url, allow_generator=False):
    cache_key = (movie_url, allow_generator)
    if cache_key in _FINAL_LINK_CACHE:
        cache_time, final_link, server = _FINAL_LINK_CACHE[cache_key]
        if time.time() - cache_time < CACHE_TTL:
            logger.info(f"Cache Hit for {movie_url}")
            return {"final_link": final_link, "label": "Cached", "server": server}

    cookie_string = get_cookie_from_request()
    html, err = fetch_cinevood_page(movie_url, cookie_string)
    if err:
        return {"error": err}

    entries = parse_download_entries(parse_html(html))
    if not entries:
        return {"error": "Movie page me koi download entry nahi mili."}

    # OxxFile is ONLY a fallback: if the movie page has direct HubCloud links,
    # ignore OxxFile entirely.
    hub_entries = [e for e in entries if e["host"] == "hubcloud"]
    if hub_entries:
        entries = hub_entries

    # 🚀 MAX SIZE FILTER (Max 6 GB)
    MAX_SIZE_GB = 6.0
    valid_entries = [e for e in entries if e["size_gb"] <= MAX_SIZE_GB]

    if not valid_entries:
        # अगर सारे लिंक 6GB से बड़े हैं, तो सबसे छोटी साइज वाला चुन लो
        valid_entries = sorted(entries, key=lambda e: e["size_gb"])
    else:
        # 6GB से कम वाले लिंक्स को क्वालिटी (1080p > 720p) के हिसाब से सॉर्ट करो
        valid_entries = sorted(
            valid_entries,
            key=lambda e: (
                0 if e["quality"] == 1080 else 1 if e["quality"] == 720 else 2,
                0 if e["host"] == "hubcloud" else 1 if e["host"] == "oxxfile" else 2,
            ),
        )

    # Try entries in quality order until one resolves with the copied hdhub flow.
    # (Some 1080p entries only expose the non-resumable 10Gbps button.)
    for best in valid_entries:
        if best["host"] == "hubcloud":
            final, server = resolve_hubcloud_final(
                best["id"], allow_generator=allow_generator
            )
            if final:
                _FINAL_LINK_CACHE[cache_key] = (time.time(), final, server)
                return {"final_link": final, "label": best["label"], "server": server}
        elif best["host"] == "oxxfile":
            # Old movies (>8 months) have no direct HubCloud link; OxxFile
            # exposes HubCloud via its /api/s/<code>/hubcloud/ redirect.
            hub_url = extract_hubcloud_from_oxxfile(best["href"])
            hub_id = hubcloud_id(hub_url or "")
            if hub_id:
                final, server = resolve_hubcloud_final(
                    hub_id, allow_generator=allow_generator
                )
                if final and (allow_generator or _link_playable(final)):
                    _FINAL_LINK_CACHE[cache_key] = (time.time(), final, server)
                    return {"final_link": final, "label": best["label"], "server": server}
                if final:
                    logger.warning(
                        f"[OxxFile] Dead/quota link, trying next: {best['label']}"
                    )

    return {"error": "HubCloud/OxxFile chain resolve nahi hui (links dead ya Google quota exceeded)."}


def hubcloud_id(url):
    m = HUBCLOUD_URL_RE.search(url or "")
    return m.group(1) if m else None


# ================= SAVED MOVIES =================
def get_valid_saved():
    data = _rtdb_get()
    if not data:
        return {}
    now = time.time()
    valid = {}
    expired = []
    for key, val in data.items():
        if isinstance(val, dict) and "saved_at" in val and "title" in val:
            if now - val.get("saved_at", 0) <= SAVED_DURATION:
                valid[val["title"]] = val
            else:
                expired.append(key)
        else:
            expired.append(key)
    if expired:
        _rtdb_patch({k: None for k in expired})
    return valid


# ================= FLASK ROUTES =================
@app.route("/")
def home():
    saved_list = []
    for t, d in get_valid_saved().items():
        url = d.get("url", "")
        saved_list.append(
            {
                "title": t,
                "title_q": quote(t, safe=""),
                "enc_url": safe_b64encode(url),
                "is_direct": any(
                    dom in url for dom in ["hubcloud", "hubdrive", "drivehub", "oxxfile"]
                ),
            }
        )
    return render_template("index.html", saved_movies=saved_list)


@app.route("/search")
def search():
    query = request.args.get("q", "").strip()
    mode = request.args.get("mode", "auto").strip()
    if mode not in ("auto", "manual"):
        mode = "auto"
    if not query:
        return redirect("/")
    results = search_movies(query)
    formatted = [
        {
            "title": m["title"],
            "enc_url": safe_b64encode(m["url"]),
            "title_q": quote(m["title"], safe=""),
        }
        for m in results
    ]
    return render_template("search.html", query=query, results=formatted, mode=mode)


@app.route("/manual")
def manual_links():
    encoded_url = request.args.get("url")
    title = unquote(request.args.get("title", "Movie Links"))
    movie_url = safe_b64decode(encoded_url)
    if not movie_url:
        return "Invalid URL", 400
    try:
        html, err = fetch_cinevood_page(movie_url, HARDCODED_COOKIE)
        if err:
            return f"Error: {err}", 500

        entries = parse_download_entries(parse_html(html))
        # OxxFile is only a fallback: ignore it when direct HubCloud links exist.
        hub_entries = [e for e in entries if e["host"] == "hubcloud"]
        if hub_entries:
            entries = hub_entries
        formatted = []
        for entry in entries:
            # Manual page lists only links we can fully resolve (HubCloud/OxxFile)
            if entry["host"] not in ("hubcloud", "oxxfile"):
                continue
            formatted.append(
                {
                    "text": entry["label"],
                    "enc_url": safe_b64encode(entry["href"]),
                    "title_q": quote(f"{title} - {entry['label']}", safe=""),
                    "type": "pack",
                }
            )

        return render_template("manual.html", title=title, links=formatted)
    except Exception as e:
        return f"Error: {e}", 500


def _redirect_final(final_link):
    """hdhub PixelDrain CDN converter: /api/file/ -> viewer /u/ on same CDN."""
    if "cdn.pixeldrain.eu.cc/" in final_link:
        try:
            r = session.get(final_link, allow_redirects=False, timeout=10)
            loc = r.headers.get("Location", "")
            if "/api/file/" in loc:
                viewer_on_cdn = loc.replace("/api/file/", "/u/")
                return redirect(viewer_on_cdn, code=302)
        except Exception as e:
            logger.error(f"CDN resolve error: {e}")
    return redirect(final_link, code=302)


def _redirect_player(final_link):
    """Player mode: PixelDrain must be the direct stream, never the /u/ viewer.

    https://cdn41.pixeldrain.eu.cc/u/<id> (HTML page) -> https://cdn.pixeldrain.eu.cc/<id>
    The canonical host 302s to <cdnNN>/api/file/<id>, which VLC can stream and seek.
    """
    m = PIXELDRAIN_ID_RE.search(final_link or "")
    if m:
        return redirect(f"https://cdn.pixeldrain.eu.cc/{m.group(1)}", code=302)
    return _redirect_final(final_link)


def _link_playable(url):
    """Quick Range probe so we don't hand VLC a dead/403 link."""
    try:
        r = session.get(
            url,
            headers={"Range": "bytes=0-1023"},
            allow_redirects=True,
            stream=True,
            timeout=12,
        )
        try:
            ctype = (r.headers.get("Content-Type") or "").lower()
            return r.status_code in (200, 206) and (
                "video" in ctype
                or "audio" in ctype
                or "octet-stream" in ctype
                or "matroska" in ctype
            )
        finally:
            r.close()
    except Exception as e:
        logger.warning(f"Link probe failed: {e}")
        return False


def _resolve_oxxfile_link(oxxfile_url, allow_generator=False):
    """OxxFile URL -> HubCloud drive -> final link.

    Player mode (allow_generator=False): only a directly playable link.
    Download mode (allow_generator=True): may return the 10Gbps generator page.
    """
    hub_url = extract_hubcloud_from_oxxfile(oxxfile_url)
    hub_id = hubcloud_id(hub_url or "")
    if not hub_id:
        return None
    final_link, _server = resolve_hubcloud_final(
        hub_id, allow_generator=allow_generator
    )
    if not final_link:
        return None
    if allow_generator:
        return final_link
    return final_link if _link_playable(final_link) else None


@app.route("/play_direct")
def play_direct():
    encoded_url = request.args.get("url")
    if not encoded_url:
        return "No URL provided", 400

    target_url = safe_b64decode(encoded_url)
    if not target_url:
        return "Invalid URL", 400

    try:
        hub_id = hubcloud_id(target_url)
        if hub_id:
            final_link, _server = resolve_hubcloud_final(
                hub_id, allow_generator=True
            )
            if final_link:
                return _redirect_final(final_link)
            return "Failed to extract download link from this HubCloud URL.", 500

        if OXXFILE_URL_RE.search(target_url):
            final_link = _resolve_oxxfile_link(target_url, allow_generator=True)
            if final_link:
                return _redirect_final(final_link)
            return "Failed to extract download link from this OxxFile URL.", 500

        # Fallback: treat the target as a CineVood movie page
        result = get_final_download_link(target_url, allow_generator=True)
        if "error" in result:
            return result["error"], 500
        return _redirect_final(result["final_link"])
    except Exception as e:
        logger.error(f"Play Direct Error: {e}")
        return "Error during extraction", 500


@app.route("/save", methods=["POST"])
def save():
    title = unquote(request.form.get("title", "")).strip()
    enc_url = request.form.get("url", "").strip()
    if title and enc_url:
        movie_url = safe_b64decode(enc_url)
        if movie_url:
            _rtdb_patch(
                {
                    _key(title): {
                        "title": title,
                        "url": movie_url,
                        "saved_at": time.time(),
                    }
                }
            )
    return redirect("/")


@app.route("/remove", methods=["POST"])
def remove():
    title = unquote(request.form.get("title", "")).strip()
    if title:
        _rtdb_delete(_key(title))
    return redirect("/")


# ================= M3U PLAYLIST (CINEVOOD LATEST ONLY) =================
def _fetch_latest_page(page):
    """Scrape one CineVood homepage/latest page for the M3U playlist."""
    try:
        url = f"{BASE_URL}/" if page == 1 else f"{BASE_URL}/page/{page}/"
        html, err = fetch_cinevood_page(url, HARDCODED_COOKIE)
        if err:
            return []
        soup = parse_html(html)
        items = []
        for h2 in soup.find_all("h2", class_=re.compile(r"front-view-title")):
            a = h2.find("a", href=True)
            if not a:
                continue
            title = a.get_text(" ", strip=True)
            href = urljoin(BASE_URL, a["href"])
            if not title or not href.startswith(BASE_URL):
                continue
            title = re.sub(r"\s*CineVood\s*$", "", title, flags=re.I).strip()

            logo = ""
            article = h2.find_parent("article")
            if article:
                img = article.find("img", class_=re.compile(r"wp-post-image"))
                if img and img.get("src"):
                    logo = img["src"]

            items.append((href, logo, title))
        return items
    except Exception:
        return []


@app.route("/playlist.m3u")
def get_playlist():
    global m3u_cache
    now = time.time()
    if m3u_cache["items"] is not None and now < m3u_cache["expiry"]:
        all_items = m3u_cache["items"]
    else:
        all_items = []
        with ThreadPoolExecutor(max_workers=10) as executor:
            for page_items in executor.map(_fetch_latest_page, range(1, 11)):
                all_items.extend(page_items)
        m3u_cache["items"], m3u_cache["expiry"] = all_items, now + 3600

    # Build URLs per-request so the scheme/host matches the client
    # (http for localhost, https behind a proxy). Never hardcode https here.
    base = external_base_url()
    lines = ["#EXTM3U"]
    seen = set()
    for full_url, logo, title in all_items:
        if full_url in seen:
            continue
        seen.add(full_url)
        lines.append(
            f'#EXTINF:-1 tvg-logo="{logo}" group-title="CineVood Latest",{title}'
        )
        lines.append(f"{base}/play?url={safe_b64encode(full_url)}&player=1")

    saved = get_valid_saved()
    for t, d in saved.items():
        lines.append(f'#EXTINF:-1 group-title="⭐ CineVood Saved",{t}')
        lines.append(f"{base}/play?url={safe_b64encode(d['url'])}&player=1")

    return Response("\n".join(lines) + "\n", mimetype="audio/x-mpegurl")


@app.route("/play")
def play_movie():
    """PLAYER ROUTE: Direct file link for VLC/Tivimate."""
    encoded_url = request.args.get("url")
    movie_url = safe_b64decode(encoded_url)
    if not movie_url:
        return "Invalid URL", 400
    # M3U entries carry player=1; browser Download/Play links don't.
    player_mode = request.args.get("player") == "1"
    redirect_link = _redirect_player if player_mode else _redirect_final
    try:
        # Saved manual links are direct HubCloud URLs
        hub_id = hubcloud_id(movie_url)
        if hub_id:
            final_link, _server = resolve_hubcloud_final(hub_id)
            if final_link:
                return redirect_link(final_link)
            logger.warning("[Play] No playable HubCloud link")
            return "No playable link found.", 404

        if OXXFILE_URL_RE.search(movie_url):
            final_link = _resolve_oxxfile_link(movie_url)
            if final_link:
                return redirect_link(final_link)
            logger.warning("[Play] OxxFile has no playable link")
            return "No playable link found.", 404

        result = get_final_download_link(movie_url)
        if "error" in result:
            logger.warning(f"[Play] {result['error']}")
            return "No playable link found.", 404
        return redirect_link(result["final_link"])
    except Exception as e:
        logger.error(f"Play Error: {e}")
        return "Error during extraction", 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port, threaded=True)
