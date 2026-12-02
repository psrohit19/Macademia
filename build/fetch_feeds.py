#!/usr/bin/env python3
"""Macademia feed builder: pulls publisher YouTube channels + news RSS into feed.json.
Usage: python3 fetch_feeds.py OUT_PATH
"""
import json, re, subprocess, sys, time, html, zlib, urllib.parse
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor

# key, display name, category, colour, youtube channel id or None, rss url or None
# INCLUSION RULE (see PUBLISHERS.md). A source is listed only if ALL are true:
#  1. It is a team, not a solo creator: a newsroom, magazine, studio, broadcaster, research firm or
#     institution, OR an independent show/publication with 2+ regular hosts or writers plus production
#     or research support (e.g. Acquired). One-person creator brands are out, even with staff.
#  2. It works to professional standards: researched, sourced, edited content; a public team page.
#  3. The feed is the organisation's own official channel (verified YouTube channel, own site RSS,
#     official podcast feed, or the organisation's own Substack).
#  4. It is active: 2+ years old and publishing at least weekly.
# Never: user-generated content, individual creators or influencers, personal newsletters, fan channels.
PUBLISHERS = [
    ("natgeo", "National Geographic", "Nature", "#E8B10D", "UCpVm7bg6pXKo1Pr6k5kxG9A", None),
    ("topgear", "Top Gear", "Auto", "#111111", "UCjOl2AUblVmg2rA_cRgZkFg", None),
    ("cnn", "CNN", "News", "#CC0000", "UCupvZG-5ko_eiXAupbDfxWw", None),
    ("indiatoday", "India Today", "India", "#C8102E", "UCYPvAwZP8pZhSMW8qs7cVCw", "https://www.indiatoday.in/rss/home"),
    ("wsj", "The Wall Street Journal", "Business", "#222222", "UCK7tptUDHh-RYDsdxO1-5QQ", None),
    ("bbc", "BBC News", "News", "#BB1919", "UC16niRr50-MSBwiO3YDb3RA", "https://feeds.bbci.co.uk/news/rss.xml"),
    ("vox", "Vox", "Explainers", "#D4A900", "UCLXo7UDZvByw2ixzpQCufnA", None),
    ("bloomberg", "Bloomberg Television", "Markets", "#2800D7", "UCIALMKvObZNtJ6AmdCLP7Lg", None),
    ("economist", "The Economist", "World", "#E3120B", "UC0p5jTq6Xx_DosDFxVXnWaQ", None),
    ("aljazeera", "Al Jazeera English", "World", "#B8860B", "UCNye-wNBqNL5ZzHSJj3l8Bg", "https://www.aljazeera.com/xml/rss/all.xml"),
    ("verge", "The Verge", "Tech", "#5200FF", None, "https://www.theverge.com/rss/index.xml"),
    ("et", "The Economic Times", "Business", "#B0421E", None, "https://economictimes.indiatimes.com/rssfeedstopstories.cms"),
    ("techcrunch", "TechCrunch", "Startups", "#0A9E01", None, "https://techcrunch.com/feed/"),
    # podcasts (public RSS of shows also on Spotify)
    ("thedaily", "The Daily (NYT)", "Podcast", "#111111", None, "https://feeds.simplecast.com/54nAGcIl", "podcast"),
    ("thejournal", "The Journal (WSJ)", "Podcast", "#0274B6", None, "https://video-api.wsj.com/podcast/rss/wsj/the-journal", "podcast"),
    ("bbcglobal", "BBC Global News Podcast", "Podcast", "#BB1919", None, "https://podcasts.files.bbci.co.uk/p02nq0gn.rss", "podcast"),
    ("planetmoney", "Planet Money (NPR)", "Podcast", "#2D6A4F", None, "https://feeds.npr.org/510289/podcast.xml", "podcast"),
    ("hardfork", "Hard Fork (NYT)", "Podcast", "#7A2E8E", None, "https://feeds.simplecast.com/l2i9YnTd", "podcast"),
    ("a16z", "The a16z Show", "Podcast", "#F26722", None, "https://feeds.simplecast.com/JGE3yC0V", "podcast"),
    ("vergecast", "The Vergecast", "Podcast", "#5200FF", None, "https://feeds.megaphone.fm/vergecast", "podcast"),
    ("acquired", "Acquired", "Podcast", "#1C3D5A", None, "https://feeds.transistor.fm/acquired", "podcast"),
    # professional Substack newsletters
    ("thefp", "The Free Press", "Newsletter", "#1A1A1A", None, "https://www.thefp.com/feed", "newsletter"),
    ("semianalysis", "SemiAnalysis", "Newsletter", "#0B6E99", None, "https://newsletter.semianalysis.com/feed", "newsletter"),
]
PUBLISHERS = [p if len(p) == 7 else p + ("article",) for p in PUBLISHERS]
CURATED = {p[0] for p in PUBLISHERS}
PRIOR = {}


def load_catalog(path):
    """Add the auto-built catalogue (build/catalog.py) to the curated list."""
    import os
    if not os.path.exists(path):
        return
    known = {p[4] for p in PUBLISHERS if p[4]} | {p[5] for p in PUBLISHERS if p[5]}
    for c in json.load(open(path)):
        if (c.get("yt") and c["yt"] in known) or (c.get("rss") and c["rss"] in known):
            continue
        PUBLISHERS.append((c["key"], c["name"], c["cat"], c["color"], c.get("yt"), c.get("rss"), c.get("kind", "article")))
        r = c.get("rank") or 0
        PRIOR[c["key"]] = 1.3 if r >= 1e6 else 1.1 if r >= 1e5 else (1.15 if c.get("src") == "apple" else 0.9 if not r else 0.85)
PER_SOURCE = 10
MAX_AGE_DAYS = {"article": 3, "video": 7, "short": 7, "podcast": 45, "newsletter": 30}
CAP = {"article": 10, "podcast": 3, "newsletter": 3}
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015",
      "media": "http://search.yahoo.com/mrss/"}


TOPICS = {
    "Politics": r"election|parliament|minister|bill|government|president|senate|congress|vote|voting|modi|trump|delimitation|policy|lok sabha|rajya sabha|bjp|opposition|party|mp|mla|prime minister|white house|cabinet|reform",
    "Markets": r"stock|stocks|market|markets|shares|investor|investors|sensex|nifty|fed|rate cut|rates|inflation|bond|earnings|ipo|economy|gdp|buffett|berkshire|recession|tariff|tariffs|trade|rupee|dollar|oil price",
    "Business": r"company|ceo|deal|startup|startups|funding|acquisition|revenue|brand|retail|founder|layoffs|business|profit|valuation",
    "AI": r"ai|a\.i\.|artificial intelligence|chatgpt|openai|gemini|anthropic|claude|llm|llms|machine learning|chatbot|agents?",
    "Tech": r"apple|google|microsoft|iphone|android|app|apps|software|xbox|gadget|smartphone|chip|chips|nvidia|semiconductor|crypto|bitcoin|meta|amazon|tech|cyber|hack|hacking|hackers|breach|data breach|mastodon|social media|youtube|samsung|laptop|pixel",
    "Science": r"space|nasa|isro|star|stars|galaxy|milky way|planet|research|scientists?|study|physics|moon|mars|rocket|astronaut|telescope|vomit comet|cryptography|quantum|biology|life",
    "Nature": r"wildlife|animal|animals|ocean|forest|species|shark|sharks|bird|birds|nature|whale|tiger|lion|elephant|reef|national park",
    "Climate": r"climate|storm|flood|floods|heat|weather|emissions|carbon|cyclone|rain|energy|solar|drought|winter storm|wildfire|pollution|smog",
    "Autos": r"car|cars|ev|evs|electric vehicle|supercar|ferrari|porsche|hennessey|venom|first drive|f1|formula 1|lamborghini|bmw|mercedes|tesla|track|horsepower|hp",
    "Sport": r"cricket|football|match|world cup|olympic|olympics|tennis|nba|ipl|goal|league|boxing|championship|tournament|player|coach|fifa",
    "Conflict": r"war|gaza|israel|israeli|ukraine|russia|iran|iranian|military|strike|strikes|missile|attack|navy|troops|ceasefire|hamas|hezbollah|settlers|seized",
    "Health": r"health|cancer|vaccine|hospital|disease|medical|drug|drugs|doctor|virus|obesity|mental health|diet|nutrition|assistance dogs",
    "Culture": r"film|movie|music|book|books|art|festival|culture|celebrity|tv|series|album|recap|fashion|food",
    "India": r"india|indian|delhi|mumbai|bengaluru|bangalore|kolkata|chennai|hyderabad|modi|rahul gandhi|bjp|congress|rjd|tmc|bihar|kerala|isro|rupee|sensex|nifty|lok sabha|rajya sabha|mahua",
    "US": r"us|u\.s\.|america|american|trump|washington|white house|wall street|federal reserve|new york",
    "UK": r"uk|britain|british|london|england|bbc|starmer|middlesbrough",
    "Middle East": r"gaza|israel|iran|saudi|uae|dubai|syria|lebanon|strait of hormuz|middle east|west bank",
    "China": r"china|chinese|beijing|xi jinping|taiwan",
    "Europe": r"europe|european|eu|germany|france|spain|italy|brussels",
}
GENRES = [
    ("Live", r"live|breaking|updates"),
    ("Explainer", r"explained|explainer|how to|how does|why|what is|what are|the truth about|understanding"),
    ("Interview", r"interview|exclusive|in conversation|speaks to|with ceo"),
    ("Review", r"review|first drive|tested|vs\.?|hands-on|test track"),
    ("Analysis", r"analysis|opinion|essay|deep dive|lessons|learn from|outlook|forecast"),
]
CAT_TAG = {"Nature": "Nature", "Auto": "Autos", "Markets": "Markets", "Business": "Business", "Tech": "Tech", "Startups": "Business", "India": "India", "Explainers": None, "World": None, "News": None, "Podcast": None, "Newsletter": None}
_RX = {k: re.compile(r"\b(?:" + v + r")\b", re.I) for k, v in TOPICS.items()}
_GX = [(k, re.compile(r"\b(?:" + v + r")\b", re.I)) for k, v in GENRES]


def tag(x, pub):
    head = x["title"]
    body = x["title"] + " " + x.get("desc", "")[:200]
    scored = []
    for k, rx in _RX.items():
        h = len(rx.findall(head)) * 2 + len(rx.findall(body))
        if h:
            scored.append((h, k))
    scored.sort(reverse=True)
    tags = [k for _, k in scored[:3]]
    c = CAT_TAG.get(pub[2])
    if c and c not in tags:
        tags = (tags + [c])[:3] if len(tags) < 3 else tags
    if not tags:
        tags = ["World"]
    genre = next((g for g, rx in _GX if rx.search(head)), None)
    if not genre:
        genre = {"newsletter": "Analysis", "podcast": "Conversation", "short": "Quick take", "video": "Report", "article": "News"}[x["kind"]]
    x["tags"] = tags
    x["genre"] = genre


def get(url):
    r = subprocess.run(["curl", "-sL", "-m", "20", url], capture_output=True)
    return r.stdout


def status(url):
    r = subprocess.run(["curl", "-s", "-m", "15", "-o", "/dev/null", "-w", "%{http_code}", "-I", url],
                       capture_output=True, text=True)
    return r.stdout.strip()


def clean(t, n=300):
    t = html.unescape(re.sub(r"<[^>]+>", " ", t or ""))
    t = re.sub(r"\s+", " ", t).strip()
    return t[:n]


def fmt_dur(d):
    try:
        parts = [int(float(x)) for x in d.split(":")]
        secs = 0
        for v in parts:
            secs = secs * 60 + v
        return f"{secs // 60} min" if secs else ""
    except Exception:
        return ""


def ts_of(s):
    try:
        return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
    except Exception:
        try:
            return int(parsedate_to_datetime(s).timestamp())
        except Exception:
            return 0


def youtube(p):
    key, name, cat, col, cid, _, _k = p
    out = []
    try:
        root = ET.fromstring(get(f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}"))
    except Exception:
        return out
    for e in root.findall("a:entry", NS)[:(PER_SOURCE if key in CURATED else 3)]:
        vid = e.findtext("yt:videoId", "", NS)
        title = e.findtext("a:title", "", NS)
        if "paid content" in title.lower():
            continue
        g = e.find("media:group", NS)
        desc = g.findtext("media:description", "", NS) if g is not None else ""
        st = g.find("media:community/media:statistics", NS) if g is not None else None
        out.append({"id": "yt-" + vid, "pub": key, "kind": "video", "title": clean(title, 200),
                    "url": f"https://www.youtube.com/watch?v={vid}", "vid": vid,
                    "ts": ts_of(e.findtext("a:published", "", NS)), "desc": clean(desc),
                    "views": int(st.get("views", 0)) if st is not None else 0})
    return out


def rss(p):
    key, name, cat, col, _, url, kind = p
    out = []
    try:
        root = ET.fromstring(get(url))
    except Exception:
        return out
    items = root.findall(".//item") or root.findall("a:entry", NS)
    for i, it in enumerate(items[:(CAP[kind] if key in CURATED else (2 if kind == "podcast" else 3))]):
        title = it.findtext("title") or it.findtext("a:title", "", NS)
        link = (it.findtext("link") or "").strip()
        if not link:
            l = it.find("a:link", NS)
            link = l.get("href", "") if l is not None else ""
        when = it.findtext("pubDate") or it.findtext("a:published", "", NS) or it.findtext("a:updated", "", NS)
        desc = it.findtext("description") or it.findtext("a:summary", "", NS) or it.findtext("a:content", "", NS)
        if not link.startswith("https://"):
            enc = it.find("enclosure")
            link = link or (enc.get("url", "") if enc is not None else "")
        if not link.startswith("https://") or not title:
            continue
        x = {"id": f"rss-{key}-{zlib.crc32(link.encode())}", "pub": key, "kind": kind,
             "title": clean(title, 200), "url": link, "ts": ts_of(when), "desc": clean(desc)}
        if kind == "podcast":
            enc = it.find("enclosure")
            au = enc.get("url", "") if enc is not None else ""
            if au.startswith("https://"):
                x["audio"] = au
            dur = it.findtext("{http://www.itunes.com/dtds/podcast-1.0.dtd}duration") or ""
            x["dur"] = fmt_dur(dur)
            x["spotify"] = "https://open.spotify.com/search/" + urllib.parse.quote(name.split(" (")[0] + " " + clean(title, 80))
        out.append(x)
    return out


def main(out_path):
    import os
    load_catalog(os.path.join(os.path.dirname(os.path.abspath(__file__)), "catalog.json"))
    print("sources:", len(PUBLISHERS))
    jobs = []
    with ThreadPoolExecutor(32) as ex:
        for p in PUBLISHERS:
            if p[4]:
                jobs.append(ex.submit(youtube, p))
            if p[5]:
                jobs.append(ex.submit(rss, p))
        items = [x for j in jobs for x in j.result()]
    EN = re.compile(r"\b(the|a|an|of|to|in|and|for|on|is|with|how|why|what|at|from|by|after|new|this|you|we|are|was|will)\b", re.I)
    JUNK = re.compile(r"live ?stream|24/7|commissioner|council meeting|board meeting|meeting \d|sermon|worship|church service|mass\b|prayer|horoscope|lottery|#short\b", re.I)
    def ok(x):
        t = x["title"]
        letters = [c for c in t if c.isalpha()]
        if letters and sum(1 for c in letters if ord(c) > 127 and not ("\u0900" <= c <= "\u097f")) / len(letters) > 0.15:
            return False
        if not any("\u0900" <= c <= "\u097f" for c in t) and not EN.search(t):
            return False
        return x["pub"] in CURATED or not JUNK.search(t)
    items = [x for x in items if ok(x)]
    now = time.time()
    items = [x for x in items if x["ts"] > now - MAX_AGE_DAYS[x["kind"]] * 86400]
    vids = [x for x in items if x["kind"] == "video"]
    with ThreadPoolExecutor(32) as ex:
        codes = list(ex.map(lambda x: status("https://www.youtube.com/shorts/" + x["vid"]), vids))
    for x, c in zip(vids, codes):
        if c == "200":
            x["kind"] = "short"
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import tagger
    mode = tagger.tag_all(items, {p[0]: p[2] for p in PUBLISHERS}, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tag_cache.json"))
    for x in items:
        x["tags"] = list(dict.fromkeys(x["topics"] + x["subs"] + ([x["region"]] if x.get("region") else [])))
    print("tagging:", mode)
    seen, uniq = set(), []
    for x in sorted(items, key=lambda x: -x["ts"]):
        if x["id"] in seen:
            continue
        seen.add(x["id"]); uniq.append(x)
    used = {x["pub"] for x in uniq}
    pubs = {k: {"name": n, "cat": c, "color": col, "q": 1.6 if k in CURATED else PRIOR.get(k, 1), **({"cur": 1} if k in CURATED else {})}
            for k, n, c, col, cid, u, kd in PUBLISHERS if k in used}
    data = {"updated": int(time.time()), "publishers": pubs, "items": uniq}
    with open(out_path, "w") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    kinds = {}
    for x in uniq:
        kinds[x["kind"]] = kinds.get(x["kind"], 0) + 1
    print(len(uniq), "items", kinds)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "feed.json")
