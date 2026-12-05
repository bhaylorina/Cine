"""
CineVood - Final Download Link (Vercel + ZenRows Edition)
========================================================
Architecture (sab datacenter-IP se verified):
  - Home listing + search.php (Referer ke saath) -> Vercel se DIRECT (free, no CF challenge)
  - Movie detail page -> CF managed challenge -> ZenRows Fetch API (mode=auto,
    residential + real browser) se HTML aata hai. Failed attempts pe charge nahi.
  - HubCloud chain (hubcloud.ist -> gamerxyt.com -> FSL/R2/PixelDrain) -> Vercel se DIRECT
  - Final link user ke browser me redirect hota hai (uska apna IP).

Deploy (Vercel):
  repo structure:
    api/index.py        <- yeh file
    requirements.txt    <- flask, requests, beautifulsoup4
    vercel.json         <- rewrites + maxDuration 60
  Vercel dashboard -> Settings -> Environment Variables:
    ZENROWS_API_KEY = <tumhari key>          (required)
    ZENROWS_MODE    = auto | protected       (optional, default auto)
  Deploy ke baad /test kholo -> poora pipeline ek report me verify ho jayega
  (movie page fetch me ~10-25 credits lagenge, failed pe charge nahi).
"""

import base64
import logging
import os
import re
import time
from urllib.parse import quote, unquote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from flask import Flask, redirect, render_template_string, request

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

app = Flask(__name__)

BASE_URL = "https://new3.cinevood.plus"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
    "Upgrade-Insecure-Requests": "1",
}
ZENROWS_API_KEY = os.environ.get("ZENROWS_API_KEY", "").strip()
ZENROWS_MODE = os.environ.get("ZENROWS_MODE", "auto").strip().lower()
ZENROWS_API = "https://api.zenrows.com/v1/"
DIRECT_TIMEOUT = 12
ZENROWS_TIMEOUT = 55

session = requests.Session()
session.headers.update(HEADERS)
_PAGE_CACHE = {}

def parse_html(html_text):
    try:
        return BeautifulSoup(html_text, "lxml")
    except Exception:
        return BeautifulSoup(html_text, "html.parser")


def safe_b64decode(data):
    try:
        if not data:
            return None
        missing = len(data) % 4
        if missing:
            data += "=" * (4 - missing)
        return base64.urlsafe_b64decode(data).decode("utf-8")
    except Exception:
        return None


def safe_b64encode(data):
    return base64.urlsafe_b64encode(data.encode()).decode()


def is_challenge(text):
    low = (text or "").lower()
    return "just a moment" in low or "challenge-platform" in low or "__cf_chl" in low


def direct_get(url, referer=None):
    headers = dict(HEADERS)
    if referer:
        headers["Referer"] = referer
    return session.get(url, headers=headers, timeout=DIRECT_TIMEOUT)


def head_ok(url):
    try:
        return session.head(url, headers=HEADERS, timeout=8).status_code == 200
    except Exception:
        return False


# ================= ZENROWS (sirf movie page ke liye) =================
def zenrows_fetch(url):
    if not ZENROWS_API_KEY:
        return None, {}, "ZENROWS_API_KEY env set nahi hai (Vercel -> Settings -> Environment Variables)."
    now = time.time()
    hit = _PAGE_CACHE.get(url)
    if hit and now - hit[0] < 600:
        return hit[1], hit[2], None
    base = {"apikey": ZENROWS_API_KEY, "url": url, "proxy_country": "in"}
    if ZENROWS_MODE == "protected":
        attempts = [({**base, "js_render": "true", "premium_proxy": "true"}, 35)]
    else:
        attempts = [
            ({**base, "premium_proxy": "true"}, 20),
            ({**base, "js_render": "true", "premium_proxy": "true"}, 35),
        ]
    last_err = "ZenRows failed"
    for params, tmo in attempts:
        try:
            r = requests.get(ZENROWS_API, params=params, timeout=tmo)
        except Exception as e:
            last_err = f"ZenRows request error: {e}"
            continue
        info = {"cost": r.headers.get("X-Request-Cost"),
                "req_id": r.headers.get("X-Request-Id"),
                "status": r.status_code}
        if r.status_code != 200:
            last_err = f"ZenRows HTTP {r.status_code}: {r.text[:180]}"
            continue
        if is_challenge(r.text):
            last_err = "ZenRows ne challenge page return kiya"
            continue
        if "hubcloud" not in r.text.lower():
            last_err = "ZenRows page me download links nahi (stripped variant)"
            continue
        _PAGE_CACHE[url] = (now, r.text, info)
        return r.text, info, None
    return None, {}, last_err

# ================= SEARCH (Vercel se direct, free) =================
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
    if movies:
        return movies
    for art in soup.select("article.latestPost"):
        a = art.select_one("a[href]")
        if not a:
            continue
        url = urljoin(BASE_URL, a["href"])
        title = (a.get("title") or a.get_text(" ", strip=True)).strip()
        title = re.sub(r"\s*CineVood\s*$", "", title, flags=re.I).strip()
        if url in seen or len(title) < 3 or url.rstrip("/") == BASE_URL:
            continue
        seen.add(url)
        movies.append({"title": title, "url": url})
    return movies


def search_movies(query, page=1):
    """Site ka asli search API: search.php. Referer REQUIRED hai (CF WAF rule)."""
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
    except Exception as e:
        logger.warning(f"search.php failed: {e}")
    q = query.lower()
    return [m for m in get_home_movies() if q in m["title"].lower() or q in m["url"].lower()]


# ================= MOVIE PAGE PARSING (h6 + sibling links layout) =================
def quality_value(label):
    if "2160" in label or "4k" in label.lower():
        return 2160
    if "1080" in label:
        return 1080
    if "720" in label:
        return 720
    if "480" in label:
        return 480
    if "360" in label:
        return 360
    return 0


def parse_download_entries(soup):
    """Current CineVood layout: har quality ka <h6> heading (filename + size),
    uske baad sibling row me HubCloud / FilePress / drivehub links."""
    entries, seen = [], set()

    def add(host, ident, href, q, size_gb, label):
        key = host + ":" + ident
        if ident and key not in seen:
            seen.add(key)
            entries.append({"host": host, "id": ident, "href": href,
                            "quality": q, "size_gb": size_gb, "label": label})

    for h6 in soup.find_all("h6"):
        heading = re.sub(r"\s+", " ", h6.get_text(" ", strip=True)).strip()
        if not heading:
            continue
        is_watch = "watch online" in heading.lower()
        q = quality_value(heading)
        if is_watch or q == 0:
            continue
        sm = re.search(r"(\d+(?:\.\d+)?)\s*(GB|MB)", heading, re.I)
        size_gb = 0.0
        if sm:
            v = float(sm.group(1))
            size_gb = v / 1024 if sm.group(2).upper() == "MB" else v
        sizepart = " [" + sm.group(0).replace(" ", "") + "]" if sm else ""
        qlabel = str(q) + "p"
        for a in h6.find_all_next(["h6", "a"]):
            if a.name == "h6":
                break
            href = (a.get("href") or "").strip()
            if not href:
                continue
            hm = re.search(r"hubcloud\.[a-z]+/drive/([A-Za-z0-9]+)", href)
            if hm:
                add("hubcloud", hm.group(1), href, q, size_gb, qlabel + sizepart + " HubCloud")
                continue
            if "hubdrive" in href or "drivehub" in href:
                add("hubdrive", href, href, q, size_gb, qlabel + sizepart + " DriveHub")
                continue
            if "filepress" in href and "/file/" in href:
                add("filepress", href, href, q, size_gb, qlabel + sizepart + " FilePress")
                continue
            if "gdflix" in href and "/file/" in href:
                add("gdflix", href, href, q, size_gb, qlabel + sizepart + " GDFlix")
    if not entries:
        for hid in dict.fromkeys(re.findall(r"hubcloud\.[a-z]+/drive/([A-Za-z0-9]+)", str(soup))):
            add("hubcloud", hid, "", 1080, 0.0, "HubCloud")
    return entries


def pick_best_entry(entries):
    if not entries:
        return None

    def key(e):
        qpref = 0 if e["quality"] == 1080 else (1 if e["quality"] == 720 else (2 if e["quality"] == 2160 else 3))
        hpref = 0 if e["host"] == "hubcloud" else (1 if e["host"] == "hubdrive" else 2)
        spref = 0 if 2.0 <= e["size_gb"] <= 6.0 else (1 if e["size_gb"] > 6.0 else 2)
        return (qpref, hpref, spref)

    return sorted(entries, key=key)[0]


# ================= HUBCLOUD CHAIN (Vercel se direct, verified clean) =================
def fsl_url(href):
    """FSL button href agar R2 URL nahi hai to page ka JS '1'+current-minute
    append karta hai click se pehle — wahi mimic."""
    if "r2.cloudflarestorage.com" in href:
        return href
    return href + "1" + str(time.localtime().tm_min)


def resolve_pixel_10g(pixel_url):
    """pixel -> workers.dev -> dl.php?link=<googleusercontent> (flaky, best effort)."""
    try:
        h1 = session.get(pixel_url, headers=HEADERS, allow_redirects=False, timeout=8)
        w = h1.headers.get("Location") or h1.headers.get("location")
        if not w or not w.startswith("http"):
            return None
        h2 = session.get(w, headers=HEADERS, allow_redirects=False, timeout=8)
        dl = h2.headers.get("Location") or h2.headers.get("location")
        if not dl:
            return None
        m = re.search(r"[?&]link=([^&]+)", dl)
        if not m:
            return None
        gu = unquote(m.group(1)).strip()
        if not gu.startswith("https://video-downloads.googleusercontent.com/"):
            return None
        hd = session.head(gu, headers=HEADERS, timeout=8)
        if hd.status_code != 200:
            return None
        ct = hd.headers.get("Content-Type", "")
        if ct and not ct.startswith(("video/", "application/octet-stream")):
            return None
        return gu
    except Exception:
        return None


def resolve_hubcloud_final(hub_id):
    """hubcloud.ist/drive/<id> -> gamerxyt.com buttons -> best direct file URL.
    Priority: FSL > FSLv2 > PixelDrain (alive) > R2 fallback > 10G.
    R2 ko HEAD mat karo (HEAD 403 deta hai, ranged GET chalta hai)."""
    try:
        hub_html = direct_get("https://hubcloud.ist/drive/" + hub_id).text
    except Exception:
        return None, None
    m = re.search(r"https?://gamerxyt\.com/hubcloud\.php\?host=hubcloud&id=[A-Za-z0-9]+&token=[A-Za-z0-9]+", hub_html)
    if not m:
        return None, None
    try:
        gamer_html = direct_get(m.group(0)).text
    except Exception:
        return None, None
    buttons = re.findall(r'<a\s+href="([^"]+)"[^>]*>\s*(?:<i[^>]*></i>\s*)?Download \[([^\]]+)\]', gamer_html)
    for href, label in buttons:
        if "fsl" in label.lower():
            name = "FSLv2" if "fslv2" in label.lower() else "FSL"
            return fsl_url(href), name
    pd_ids = []
    for href, label in buttons:
        if "pixel" in label.lower():
            pm = re.search(r"pixeldrain\.(?:dev|com)/u/([A-Za-z0-9]+)", href)
            if pm:
                pd_ids.append(pm.group(1))
    pd_ids += re.findall(r"https?://pixeldrain\.dev/u/([A-Za-z0-9]+)", gamer_html)
    for pid in dict.fromkeys(pd_ids):
        api = "https://pixeldrain.dev/api/file/" + pid
        if head_ok(api):
            return api, "PixelDrain"
    r2m = re.search(r"https?://[^\"' ]+\.r2\.cloudflarestorage\.com/[^\"' ]+", gamer_html)
    if r2m:
        return r2m.group(0), "HubCloud R2"
    for href, label in buttons:
        if "10g" in label.lower():
            u = resolve_pixel_10g(href)
            if u:
                return u, "10G"
    return None, None


def extract_hubdrive_id(url):
    try:
        html = direct_get(url).text
        m = re.search(r"hubcloud\.[a-z]+/drive/([A-Za-z0-9]+)", html)
        return m.group(1) if m else None
    except Exception:
        return None


def get_final_download_link(movie_url):
    html, info, err = zenrows_fetch(movie_url)
    if err:
        return {"error": err}
    entries = parse_download_entries(parse_html(html))
    if not entries:
        return {"error": "Movie page me koi download entry nahi mili (layout badla?)."}
    best = pick_best_entry(entries)
    if best["host"] == "hubcloud":
        final, server = resolve_hubcloud_final(best["id"])
    elif best["host"] == "hubdrive":
        hid = extract_hubdrive_id(best["href"])
        final, server = resolve_hubcloud_final(hid) if hid else (None, None)
    else:
        return {"error": "Best link " + best["host"] + " pe hai (CF-protected host) — HubCloud wala variant chahiye."}
    if not final:
        return {"error": "HubCloud chain resolve nahi hui (drive/gamerxyt page badla ya file dead)."}
    return {"final_link": final, "label": best["label"], "server": server, "cost": info.get("cost")}


# ================= PAGES =================
HOME_HTML = """<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>CineVood - Final Download Link</title>
    <style>
        body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif; background: #111; color: #fff; margin: 0; padding: 20px; }
        .container { max-width: 760px; margin: 0 auto; }
        .center { text-align: center; }
        h1, h2, h3 { margin-top: 0; }
        .search-form { display: flex; flex-wrap: wrap; gap: 10px; justify-content: center; margin: 20px 0; }
        .search-form input[type="text"] { flex: 1 1 240px; max-width: 340px; padding: 10px 12px; border-radius: 6px; border: 1px solid #333; background: #1e1e1e; color: #fff; font-size: 15px; }
        .btn { display: inline-block; padding: 9px 15px; border-radius: 6px; border: none; color: #fff; font-size: 14px; font-weight: bold; text-decoration: none; cursor: pointer; line-height: 1.2; background: #007bff; }
        .muted { color: #999; }
        a { color: #6cb2ff; }
    </style>
</head>
<body>
    <div class="container center">
        <h1>&#127916; CineVood Final Download Link</h1>
        <p>Source: <a href="https://new3.cinevood.plus/">https://new3.cinevood.plus/</a></p>
        <form action="/search" method="get" class="search-form">
            <input type="text" name="q" placeholder="Search movie..." required>
            <button type="submit" class="btn">Search</button>
        </form>
        <h3>Flow</h3>
        <p class="muted">1. Search via search.php (direct, free)<br>2. Movie page via ZenRows (CF solve)<br>3. 1080p select -&gt; HubCloud chain -&gt; final download link</p>
        <p class="muted">Vercel + ZenRows edition. Pipeline check: <a href="/test">/test</a></p>
    </div>
</body>
</html>
"""

SEARCH_HTML = """<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>CineVood - Search</title>
    <style>
        body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif; background: #111; color: #fff; margin: 0; padding: 20px; }
        .container { max-width: 760px; margin: 0 auto; }
        .back-link { color: #ddd; text-decoration: none; margin-bottom: 16px; font-weight: 600; display: inline-block; }
        .search-form { display: flex; flex-wrap: wrap; gap: 10px; justify-content: flex-start; margin-top: 4px; }
        .search-form input[type="text"] { flex: 1 1 240px; max-width: 340px; padding: 10px 12px; border-radius: 6px; border: 1px solid #333; background: #1e1e1e; color: #fff; font-size: 15px; }
        .btn { display: inline-block; padding: 9px 15px; border-radius: 6px; border: none; color: #fff; font-size: 14px; font-weight: bold; text-decoration: none; cursor: pointer; line-height: 1.2; background: #007bff; }
        .btn-play { background: #ff9f43; color: #111; }
        .card { background: #1d1d1d; padding: 14px 16px; margin: 10px 0; border-radius: 8px; display: flex; justify-content: space-between; align-items: center; gap: 12px; }
        .card-title { font-size: 14px; font-weight: 600; word-break: break-word; text-align: left; }
        .muted { color: #999; }
    </style>
</head>
<body>
    <div class="container">
        <a href="/" class="back-link">&#11013; Back</a>
        <form action="/search" method="get" class="search-form">
            <input type="text" name="q" value="{{ query }}" placeholder="Search movie..." required>
            <button type="submit" class="btn">Search</button>
        </form>
        <h3>Results for: "{{ query }}"</h3>
        {% if results %}
            {% for movie in results %}
            <div class="card">
                <span class="card-title">{{ movie.title }}</span>
                <a href="/play?url={{ movie.enc_url }}" target="_blank" rel="noopener noreferrer" class="btn btn-play">Get Final Link</a>
            </div>
            {% endfor %}
        {% else %}
            <p class="muted">No movies found.</p>
        {% endif %}
    </div>
</body>
</html>
"""

ERROR_HTML = """<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <title>CineVood - Error</title>
    <style>
        body { font-family: Arial, sans-serif; background: #111; color: #fff; margin: 0; padding: 20px; }
        .container { max-width: 760px; margin: 0 auto; }
        .center { text-align: center; }
        a { color: #6cb2ff; }
    </style>
</head>
<body>
    <div class="container center">
        <h2>&#9888; Unable to get final download link</h2>
        <p>{{ error }}</p>
        <p><a href="/">&#11013; Back to search</a></p>
    </div>
</body>
</html>
"""


# ================= FLASK ROUTES =================
@app.route("/")
def home():
    return render_template_string(HOME_HTML)


@app.route("/search")
def search():
    query = request.args.get("q", "").strip()
    results = []
    if query:
        for m in search_movies(query):
            results.append({"title": m["title"], "enc_url": safe_b64encode(m["url"])})
    return render_template_string(SEARCH_HTML, query=query, results=results)


@app.route("/play")
def play():
    encoded_url = request.args.get("url", "").strip()
    movie_url = safe_b64decode(encoded_url) or encoded_url if encoded_url else None
    if not movie_url or not movie_url.startswith("http"):
        return "Invalid movie URL provided", 400
    result = get_final_download_link(movie_url)
    if "error" in result:
        return render_template_string(ERROR_HTML, error=result["error"]), 404
    logger.info(f"[OK] {result.get('label')} via {result.get('server')} (cost {result.get('cost')})")
    return redirect(result["final_link"], code=302)


@app.route("/test")
def test():
    """Poora pipeline ek report me verify karo. Movie-page step me credits
    lagenge (~10-25, failed pe charge nahi)."""
    rows = []

    def row(name, ok, detail):
        mark = "PASS" if ok else "FAIL"
        rows.append(f"<tr><td>{name}</td><td>{mark}</td><td>{detail}</td></tr>")

    row("ZENROWS_API_KEY", bool(ZENROWS_API_KEY), "set hai" if ZENROWS_API_KEY else "MISSING - env me daalo")
    try:
        r = direct_get(BASE_URL)
        row("Home (direct)", r.status_code == 200 and not is_challenge(r.text), f"HTTP {r.status_code}, {len(r.text)} bytes")
    except Exception as e:
        row("Home (direct)", False, str(e)[:120])
    try:
        r = direct_get(BASE_URL + "/search.php?q=jailer&page=1", referer=BASE_URL + "/search.html")
        found = (r.json().get("found") if r.status_code == 200 else None)
        row("search.php + Referer (direct)", r.status_code == 200, f"HTTP {r.status_code}, found={found}")
    except Exception as e:
        row("search.php + Referer (direct)", False, str(e)[:120])
    try:
        r = direct_get("https://hubcloud.ist/")
        row("hubcloud.ist (direct)", r.status_code == 200, f"HTTP {r.status_code}")
    except Exception as e:
        row("hubcloud.ist (direct)", False, str(e)[:120])

    sample = None
    movies = get_home_movies()
    if movies:
        sample = movies[0]["url"]
    if sample and ZENROWS_API_KEY:
        html, info, err = zenrows_fetch(sample)
        if err:
            row("Movie page via ZenRows", False, err[:200])
        else:
            entries = parse_download_entries(parse_html(html))
            row("Movie page via ZenRows", True,
                f"{len(html)} bytes, cost={info.get('cost')}, entries={len(entries)}, url={sample}")
            if entries:
                best = pick_best_entry(entries)
                row("Best entry", True, best["label"] + " host=" + best["host"])
                if best["host"] == "hubcloud":
                    final, server = resolve_hubcloud_final(best["id"])
                    row("HubCloud chain", bool(final), (server or "-") + " -> " + (final[:100] if final else "resolve failed"))
                elif best["host"] == "hubdrive":
                    hid = extract_hubdrive_id(best["href"])
                    final, server = resolve_hubcloud_final(hid) if hid else (None, None)
                    row("DriveHub->HubCloud chain", bool(final), (server or "-") + " -> " + (final[:100] if final else "resolve failed"))
                else:
                    row("Best entry host", False, best["host"] + " (CF-protected, skip)")
    elif not sample:
        row("Sample movie", False, "home listing khali")
    body = "".join(rows)
    return ("<!DOCTYPE html><html><head><meta charset='UTF-8'><title>Pipeline Test</title>"
            "<style>body{font-family:Arial;background:#111;color:#fff;padding:20px}"
            "table{border-collapse:collapse;width:100%;max-width:900px}td,th{border:1px solid #333;padding:8px;font-size:13px;text-align:left}"
            "a{color:#6cb2ff}</style></head><body><h2>Pipeline Test</h2>"
            "<table><tr><th>Step</th><th>Result</th><th>Detail</th></tr>" + body + "</table>"
            "<p><a href='/'>&#11013; Home</a></p></body></html>")
# ---- Vercel path fix: naya Flask runtime /api/index path bhejta hai ----
class _OriginalPath:
    def __init__(self, wsgi): self.wsgi = wsgi
    def __call__(self, environ, start_response):
        orig = environ.get("HTTP_X_VERCEL_ORIGINAL_PATH", "")
        if orig.startswith("/"):
            environ["PATH_INFO"] = orig
        return self.wsgi(environ, start_response)

app.wsgi_app = _OriginalPath(app.wsgi_app)

app.add_url_rule("/api/index", "home", home)
app.add_url_rule("/api/index/", "home", home)
app.add_url_rule("/api/index/search", "search", search)
app.add_url_rule("/api/index/play", "play", play)
app.add_url_rule("/api/index/test", "test", test)
@app.route("/raw")
def raw():
    ms = get_home_movies()
    if not ms:
        return "home listing empty", 500
    html, info, err = zenrows_fetch(ms[0]["url"])
    if err:
        return "ERR: " + err, 500
    return app.response_class(html, mimetype="text/plain")

app.add_url_rule("/api/index/raw", "raw", raw)
if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port, threaded=True)
