import base64
import logging
import os
import re
import time
from urllib.parse import quote, unquote, urljoin
import concurrent.futures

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

DIRECT_TIMEOUT = 8 # कम टाइमआउट ताकि Vercel जल्दी रिस्पॉन्ड करे
session = requests.Session()
session.headers.update(HEADERS)

# 🚀 CACHE OPTIMIZATION
_PAGE_CACHE = {}  # मूवी पेज के HTML के लिए
_FINAL_LINK_CACHE = {} # डायरेक्ट डाउनलोड लिंक के लिए (ताकि बार-बार चेक न करना पड़े)
CACHE_TTL = 3600 # 1 घंटे तक कैश मेमोरी में रहेगा

def parse_html(html_text):
    try: return BeautifulSoup(html_text, "lxml")
    except: return BeautifulSoup(html_text, "html.parser")

def safe_b64decode(data):
    try:
        if not data: return None
        missing = len(data) % 4
        if missing: data += "=" * (4 - missing)
        return base64.urlsafe_b64decode(data).decode("utf-8")
    except: return None

def safe_b64encode(data): return base64.urlsafe_b64encode(data.encode()).decode()

def is_challenge(text):
    low = (text or "").lower()
    return "just a moment" in low or "challenge-platform" in low

def direct_get(url, referer=None):
    headers = dict(HEADERS)
    if referer: headers["Referer"] = referer
    return session.get(url, headers=headers, timeout=DIRECT_TIMEOUT)

def head_ok(url):
    try: return session.head(url, headers=HEADERS, timeout=5).status_code == 200
    except: return False

# ================= COOKIE FETCH LOGIC =================
def get_cookie_from_request():
    raw_cookie = request.cookies.get("user_cf_cookie")
    if raw_cookie: return unquote(raw_cookie)
    return os.environ.get("CF_COOKIE", "")

def fetch_cinevood_page(url, cookie_string):
    if not cookie_string:
        return None, "Cookie Missing! होम पेज पर जाकर (?admin=mysecret) से कुकी अपडेट करें।"
    
    now = time.time()
    hit = _PAGE_CACHE.get(url)
    if hit and now - hit[0] < 600:
        return hit[1], None

    headers = CINEVOOD_HEADERS.copy()
    headers['Cookie'] = cookie_string

    try:
        r = requests.get(url, headers=headers, timeout=10)
        if r.status_code == 200:
            _PAGE_CACHE[url] = (now, r.text)
            return r.text, None
        elif r.status_code == 403:
            return None, "403 Forbidden: कुकी एक्सपायर हो गई है। होम पेज (?admin=mysecret) से नई कुकी अपडेट करें।"
        else:
            return None, f"HTTP Error: {r.status_code}"
    except Exception as e:
        return None, f"Request failed: {e}"

# ================= SEARCH & PARSING =================
def get_home_movies():
    try:
        resp = direct_get(BASE_URL)
        if resp.status_code != 200: return []
    except: return []
    soup = parse_html(resp.text)
    movies, seen = [], set()
    for h2 in soup.find_all("h2", class_=re.compile(r"front-view-title")):
        a = h2.find("a", href=True)
        if not a: continue
        url = urljoin(BASE_URL, a["href"])
        title = a.get_text(" ", strip=True)
        if not url.startswith(BASE_URL) or url in seen or len(title) < 3: continue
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
                if not title or not link: continue
                url = link if link.startswith("http") else urljoin(BASE_URL, link)
                if url in seen: continue
                seen.add(url)
                title = re.sub(r"\s*CineVood\s*$", "", title, flags=re.I).strip()
                out.append({"title": title, "url": url})
            return out
    except: pass
    q = query.lower()
    return [m for m in get_home_movies() if q in m["title"].lower()]

def quality_value(label):
    if "2160" in label or "4k" in label.lower(): return 2160
    if "1080" in label: return 1080
    if "720" in label: return 720
    if "480" in label: return 480
    return 0

def parse_download_entries(soup):
    entries, seen = [], set()
    def add(host, ident, href, q, size_gb, label):
        key = host + ":" + ident
        if ident and key not in seen:
            seen.add(key)
            entries.append({"host": host, "id": ident, "href": href, "quality": q, "size_gb": size_gb, "label": label})

    for h6 in soup.find_all("h6"):
        heading = re.sub(r"\s+", " ", h6.get_text(" ", strip=True)).strip()
        is_watch = "watch online" in heading.lower()
        q = quality_value(heading)
        if is_watch or q == 0: continue
        sm = re.search(r"(\d+(?:\.\d+)?)\s*(GB|MB)", heading, re.I)
        size_gb = (float(sm.group(1)) / 1024 if sm.group(2).upper() == "MB" else float(sm.group(1))) if sm else 0.0
        sizepart = " [" + sm.group(0).replace(" ", "") + "]" if sm else ""
        qlabel = str(q) + "p"
        for a in h6.find_all_next(["h6", "a"]):
            if a.name == "h6": break
            href = (a.get("href") or "").strip()
            if not href: continue
            hm = re.search(r"hubcloud\.[a-z]+/drive/([A-Za-z0-9]+)", href)
            if hm:
                add("hubcloud", hm.group(1), href, q, size_gb, qlabel + sizepart + " HubCloud")
            elif "hubdrive" in href or "drivehub" in href:
                add("hubdrive", href, href, q, size_gb, qlabel + sizepart + " DriveHub")
    return entries

# ================= HUBCLOUD CHAIN =================
def fsl_url(href):
    if "r2.cloudflarestorage.com" in href: return href
    return href + "1" + str(time.localtime().tm_min)

def resolve_hubcloud_final(hub_id):
    try:
        hub_html = direct_get("https://hubcloud.ist/drive/" + hub_id).text
        m = re.search(r"https?://gamerxyt\.com/hubcloud\.php\?host=hubcloud&id=[A-Za-z0-9]+&token=[A-Za-z0-9]+", hub_html)
        if not m: return None, None
        
        gamer_html = direct_get(m.group(0)).text
        buttons = re.findall(r'<a\s+href="([^"]+)"[^>]*>\s*(?:<i[^>]*></i>\s*)?Download \[([^\]]+)\]', gamer_html)
        
        # 1. FSL Check
        for href, label in buttons:
            if "fsl" in label.lower():
                return fsl_url(href), "FSL"
                
        # 2. R2 Check
        r2m = re.search(r"https?://[^\"' ]+\.r2\.cloudflarestorage\.com/[^\"' ]+", gamer_html)
        if r2m: return r2m.group(0), "HubCloud R2"
        
        # 3. PixelDrain Check
        for href, label in buttons:
            if "pixel" in label.lower():
                pm = re.search(r"pixeldrain\.(?:dev|com)/u/([A-Za-z0-9]+)", href)
                if pm:
                    api = "https://pixeldrain.dev/api/file/" + pm.group(1)
                    if head_ok(api): return api, "PixelDrain"
    except: pass
    return None, None

# ================= 🚀 OPTIMIZED DOWNLOAD FUNCTION (With 6GB Limit) =================
def get_final_download_link(movie_url):
    # 1. Check Final Link Cache First
    if movie_url in _FINAL_LINK_CACHE:
        cache_time, final_link, server = _FINAL_LINK_CACHE[movie_url]
        if time.time() - cache_time < CACHE_TTL:
            logger.info(f"Cache Hit for {movie_url}")
            return {"final_link": final_link, "label": "Cached", "server": server}

    # 2. Fetch HTML
    cookie_string = get_cookie_from_request()
    html, err = fetch_cinevood_page(movie_url, cookie_string)
    if err: return {"error": err}
        
    entries = parse_download_entries(parse_html(html))
    if not entries: return {"error": "Movie page me koi download entry nahi mili."}
    
    # ==========================================
    # 🚀 NEW: MAX SIZE FILTER (Max 6 GB)
    # ==========================================
    MAX_SIZE_GB = 6.0
    
    # सिर्फ वही लिंक रखो जो 6GB या उससे छोटे हों
    valid_entries = [e for e in entries if e["size_gb"] <= MAX_SIZE_GB]
    
    if not valid_entries:
        # अगर सारे लिंक 6GB से बड़े हैं, तो सबसे छोटी साइज वाला लिंक चुन लो (ताकि एरर न आए)
        valid_entries = sorted(entries, key=lambda e: e["size_gb"])
    else:
        # 6GB से कम वाले लिंक्स को क्वालिटी (1080p > 720p) के हिसाब से सॉर्ट करो
        valid_entries = sorted(valid_entries, key=lambda e: (0 if e["quality"]==1080 else 1 if e["quality"]==720 else 2, 0 if e["host"]=="hubcloud" else 1))
    
    # 3. Try top 2 links (Fallback System)
    for best in valid_entries[:2]:
        if best["host"] == "hubcloud":
            final, server = resolve_hubcloud_final(best["id"])
            if final:
                _FINAL_LINK_CACHE[movie_url] = (time.time(), final, server) # Save to Cache
                return {"final_link": final, "label": best["label"], "server": server}
    
    return {"error": "HubCloud chain resolve nahi hui (links dead ho sakte hain)."}

# ================= PAGES & ROUTES =================
# (HTML strings Home, Search, Error are same as before)
HOME_HTML = """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>CineVood</title><style>body{font-family:sans-serif;background:#111;color:#fff;margin:0;padding:20px;text-align:center}.container{max-width:760px;margin:0 auto}.search-form{display:flex;gap:10px;justify-content:center;margin:20px 0}input{padding:10px;border-radius:6px;border:1px solid #333;background:#1e1e1e;color:#fff}.btn{padding:9px 15px;border-radius:6px;border:none;color:#fff;font-weight:bold;cursor:pointer;background:#007bff;text-decoration:none}.admin-box{margin-top:30px;padding:15px;background:#222;border-radius:8px;display:none;text-align:left}</style></head><body><div class="container"><h1>🎬 CineVood</h1><form action="/search" method="get" class="search-form"><input type="text" name="q" placeholder="Search movie..." required><button type="submit" class="btn">Search</button></form><div id="adminBox" class="admin-box"><h4>🛠️ Update Cookie</h4><textarea id="cookieInput" style="width:100%;height:60px;background:#111;color:#fff;margin:10px 0"></textarea><button onclick="saveCookie()" class="btn" style="background:#28a745">Save Cookie</button><span id="saveStatus" style="color:#28a745;display:none">✅ Saved!</span></div></div><script>const u=new URLSearchParams(window.location.search);if(u.get('admin')==='mysecret'){document.getElementById('adminBox').style.display='block';const s=document.cookie.split('; ').find(r=>r.startsWith('user_cf_cookie='));if(s)document.getElementById('cookieInput').value=decodeURIComponent(s.split('=')[1])}function saveCookie(){let v=document.getElementById('cookieInput').value.trim();if(v.includes('cf_clearance=')){document.cookie='user_cf_cookie='+encodeURIComponent(v)+';path=/;max-age=31536000';document.getElementById('saveStatus').style.display='inline';setTimeout(()=>document.getElementById('saveStatus').style.display='none',3000)}else alert('Invalid Cookie')}</script></body></html>"""
SEARCH_HTML = """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>Search</title><style>body{font-family:sans-serif;background:#111;color:#fff;margin:0;padding:20px}.container{max-width:760px;margin:0 auto}.card{background:#1d1d1d;padding:14px;margin:10px 0;border-radius:8px;display:flex;justify-content:space-between;align-items:center}.btn{padding:9px 15px;border-radius:6px;border:none;color:#fff;font-weight:bold;text-decoration:none;background:#ff9f43;color:#111}</style></head><body><div class="container"><a href="/" style="color:#ddd;text-decoration:none">← Back</a><h3>Results for: "{{ query }}"</h3>{% for movie in results %}<div class="card"><span>{{ movie.title }}</span><a href="/play?url={{ movie.enc_url }}" class="btn">Get Link</a></div>{% else %}<p>No movies found.</p>{% endfor %}</div></body></html>"""
ERROR_HTML = """<!DOCTYPE html><html><head><title>Error</title><style>body{font-family:sans-serif;background:#111;color:#fff;text-align:center;padding:50px}</style></head><body><h2>⚠️ Error</h2><p style="color:#ff6b6b">{{ error }}</p><a href="/" style="color:#6cb2ff">← Back</a></body></html>"""

@app.route("/")
def home(): return render_template_string(HOME_HTML)

@app.route("/search")
def search():
    query = request.args.get("q", "").strip()
    results = [{"title": m["title"], "enc_url": safe_b64encode(m["url"])} for m in search_movies(query)] if query else []
    return render_template_string(SEARCH_HTML, query=query, results=results)

@app.route("/play")
def play():
    encoded_url = request.args.get("url", "").strip()
    movie_url = safe_b64decode(encoded_url) or encoded_url if encoded_url else None
    if not movie_url or not movie_url.startswith("http"): return "Invalid URL", 400
    
    result = get_final_download_link(movie_url)
    if "error" in result:
        return render_template_string(ERROR_HTML, error=result["error"]), 404
    return redirect(result["final_link"], code=302)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
