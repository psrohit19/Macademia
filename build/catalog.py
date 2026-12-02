#!/usr/bin/env python3
"""Macademia catalogue builder.

Builds build/catalog.json: thousands of professional publishers that pass the inclusion rule
(see PUBLISHERS.md). Three sources, all organisations by construction:
  1. Wikidata: news agencies, newspapers, magazines, news websites, public broadcasters and
     news/documentary TV channels that have an official YouTube channel. Humans are excluded.
  2. Curated country news directories (awesome-RSS-feeds, English-language countries + India).
  3. Podcast charts (Apple, US/IN/GB) filtered to known professional networks and studios.
Usage: python3 catalog.py OUT_PATH
"""
import json, re, subprocess, sys, hashlib, urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

UA = "MacademiaCatalog/1.0 (https://github.com/psrohit19/Macademia)"
PALETTE = ["#7B2FF7", "#1F5BFF", "#0E9F6E", "#E0338A", "#F26B1D", "#0B7285", "#B3261E", "#5B3FD9", "#C77700", "#2F7D32"]


def get(url, timeout=60):
    r = subprocess.run(["curl", "-sL", "-m", str(timeout), "-A", UA, url], capture_output=True)
    return r.stdout


def color(key):
    return PALETTE[int(hashlib.md5(key.encode()).hexdigest(), 16) % len(PALETTE)]


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40] or "pub"


# ---------- 1. Wikidata ----------
WD_QUERY = """
SELECT ?item ?itemLabel ?yt ?countryLabel ?typeLabel (GROUP_CONCAT(DISTINCT ?langLabel; separator="|") AS ?langs)
       (GROUP_CONCAT(DISTINCT ?genreLabel; separator="|") AS ?genres) (MAX(?subs) AS ?maxsubs) WHERE {
  VALUES ?type { wd:Q192283 wd:Q2001305 wd:Q11032 wd:Q41298 wd:Q1193236 wd:Q141683 wd:Q1153191 wd:Q1126006 wd:Q15265344 wd:Q17232649 wd:Q1110794 }
  ?item wdt:P31 ?type ; wdt:P2397 ?yt .
  FILTER NOT EXISTS { ?item wdt:P31 wd:Q5 }
  FILTER NOT EXISTS { ?item wdt:P576 ?dissolved }
  OPTIONAL { ?item p:P8687 ?st . ?st ps:P8687 ?subs ; pq:P2397 ?yt2 . }
  OPTIONAL { ?item wdt:P17 ?country . }
  OPTIONAL { ?item wdt:P407|wdt:P364 ?lang . ?lang rdfs:label ?langLabel . FILTER(LANG(?langLabel)="en") }
  OPTIONAL { ?item wdt:P136 ?genre . ?genre rdfs:label ?genreLabel . FILTER(LANG(?genreLabel)="en") }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
} GROUP BY ?item ?itemLabel ?yt ?countryLabel ?typeLabel
"""
EN_COUNTRIES = {"United States", "United Kingdom", "India", "Canada", "Australia", "Ireland", "New Zealand",
                "Singapore", "South Africa", "Nigeria", "Kenya", "Pakistan", "Philippines", "Qatar",
                "United Arab Emirates", "Hong Kong", "Malaysia", "Sri Lanka", "Bangladesh", "Nepal", "Ghana"}
OK_LANGS = {"English", "Hindi"}
TV_TYPES = {"television channel", "television network", "broadcaster"}
NEWSY = re.compile(r"news|documentar|educat|business|financ|science|nature|history|sport|current affairs|public affairs|technology", re.I)
TYPE_CAT = {"news agency": "News agency", "newspaper": "Newspaper", "magazine": "Magazine", "news media": "News",
            "online newspaper": "News", "news website": "News", "public broadcaster": "Broadcaster",
            "television channel": "TV channel", "television network": "TV network", "broadcaster": "Broadcaster",
            "periodical": "Magazine"}


def wikidata():
    url = "https://query.wikidata.org/sparql?format=json&query=" + urllib.parse.quote(WD_QUERY)
    try:
        rows = json.loads(get(url, 180))["results"]["bindings"]
    except Exception as e:
        print("wikidata failed", e)
        return []
    by_yt = {}
    for b in rows:
        v = lambda k: b.get(k, {}).get("value", "")
        yt, name, typ, country = v("yt"), v("itemLabel"), v("typeLabel"), v("countryLabel")
        if not re.fullmatch(r"UC[0-9A-Za-z_-]{22}", yt) or re.fullmatch(r"Q\d+", name):
            continue
        langs = set(filter(None, v("langs").split("|")))
        if langs and not (langs & OK_LANGS):
            continue
        if not langs and country not in EN_COUNTRIES:
            continue
        if typ in TV_TYPES and not (NEWSY.search(v("genres")) or re.search(r"news|today|times|business|bbc|cnn|ndtv", name, re.I)):
            continue
        subs = float(v("maxsubs") or 0)
        if v("maxsubs") and subs < 10000:
            continue
        prev = by_yt.get(yt)
        if prev and prev["subs"] >= subs:
            continue
        by_yt[yt] = {"name": name, "cat": TYPE_CAT.get(typ, "News"), "country": country, "subs": subs, "yt": yt}
    out = []
    for yt, p in by_yt.items():
        key = "wd-" + slug(p["name"]) + "-" + yt[-4:].lower()
        out.append({"key": key, "name": p["name"], "cat": p["cat"], "color": color(key), "yt": yt, "rss": None,
                    "kind": "article", "country": p["country"], "src": "wikidata", "rank": p["subs"]})
    print("wikidata:", len(out))
    return out


# ---------- 2. Country news directories ----------
COUNTRY_OPML = ["India", "United%20States", "United%20Kingdom", "Australia", "Canada", "Ireland", "South%20Africa",
                "Nigeria", "Philippines", "Pakistan", "Bangladesh", "Hong%20Kong%20SAR%20China"]
BAD_HOST = re.compile(r"blogspot|wordpress\.com|medium\.com|substack\.com|youtube\.com|reddit\.com|tumblr", re.I)


def directories():
    out, seen = [], set()
    for c in COUNTRY_OPML:
        raw = get(f"https://raw.githubusercontent.com/spians/awesome-RSS-feeds/master/countries/with_category/{c}.opml")
        try:
            root = ET.fromstring(raw)
        except Exception:
            continue
        country = urllib.parse.unquote(c).replace(" SAR China", "")
        for o in root.iter("outline"):
            u = (o.get("xmlUrl") or "").strip()
            name = re.split(r"\s[-|:]\s", (o.get("title") or o.get("text") or "").strip())[0].strip()
            if not u.startswith("http") or not name or BAD_HOST.search(u) or u in seen:
                continue
            seen.add(u)
            u = u.replace("http://", "https://", 1)
            key = "rss-" + slug(name)
            out.append({"key": key, "name": name, "cat": "News", "color": color(key), "yt": None, "rss": u,
                        "kind": "article", "country": country, "src": "directory", "rank": 0})
    print("directories:", len(out))
    return out


# ---------- 3. Podcast networks ----------
NETWORKS = re.compile(r"\b(NPR|New York Times|BBC|Wondery|iHeart|Vox|Bloomberg|Wall Street Journal|WSJ|Economist|Guardian|CNN|"
                      r"Pushkin|Spotify Studios|Audible|Gimlet|PRX|Slate|ABC News|CBS News|NBC News|Fox News|The Atlantic|"
                      r"New Yorker|Financial Times|Reuters|Associated Press|CNBC|Forbes|Harvard Business|McKinsey|TED|"
                      r"Andreessen|a16z|Washington Post|POLITICO|Axios|Vanity Fair|Cond[eé] Nast|WIRED|The Ringer|Crooked Media|"
                      r"SiriusXM|PBS|WNYC|Freakonomics|Lemonada|Higher Ground|Al Jazeera|DW|Times of India|Hindustan Times|"
                      r"The Hindu|Indian Express|Mint|Moneycontrol|The Ken|IVM|Audioboom Studios|Stitcher|Radiotopia|"
                      r"Marketplace|American Public Media|Science Friday|Nature|Scientific American|National Geographic|"
                      r"History Channel|Smithsonian|Bloomberg Media|Puck|Semafor|Morning Brew|Acquired|The Free Press|"
                      r"Business Insider|Fortune|TIME|Newsweek|The Telegraph|The Times|Sky News|Channel 4|LBC|Global|"
                      r"Mumbai|NDTV|India Today|ThePrint|The Quint|Scroll|Newslaundry|Zerodha|Lex Fridman Podcast Network)\b", re.I)
GENRES = [1489, 1321, 1318, 1533, 1487, 1324, 1304, 1545, 1512, 1301, 1511]


def podcasts():
    ids = {}
    for cc in ("us", "in", "gb"):
        for g in GENRES:
            try:
                d = json.loads(get(f"https://itunes.apple.com/{cc}/rss/toppodcasts/limit=100/genre={g}/json"))
                for e in d["feed"].get("entry", []):
                    artist = e.get("im:artist", {}).get("label", "")
                    pid = e.get("id", {}).get("attributes", {}).get("im:id")
                    if pid and NETWORKS.search(artist):
                        ids[pid] = artist
            except Exception:
                pass
    out = []
    pids = list(ids)
    for i in range(0, len(pids), 150):
        try:
            d = json.loads(get("https://itunes.apple.com/lookup?id=" + ",".join(pids[i:i + 150])))
        except Exception:
            continue
        for r in d.get("results", []):
            fu = r.get("feedUrl") or ""
            if not fu.startswith("http"):
                continue
            name = r.get("collectionName") or ""
            key = "pod-" + slug(name)
            out.append({"key": key, "name": name, "cat": "Podcast · " + (r.get("artistName") or "")[:40], "color": color(key),
                        "yt": None, "rss": fu.replace("http://", "https://", 1), "kind": "podcast",
                        "country": "", "src": "apple", "rank": 0})
    print("podcasts:", len(out))
    return out


def main(out):
    cat = []
    with ThreadPoolExecutor(3) as ex:
        for part in ex.map(lambda f: f(), [wikidata, directories, podcasts]):
            cat += part
    seen, uniq = set(), []
    for p in cat:
        k = p["yt"] or p["rss"]
        if k in seen:
            continue
        seen.add(k)
        uniq.append(p)
    json.dump(uniq, open(out, "w"), ensure_ascii=False, separators=(",", ":"))
    print("catalogue:", len(uniq))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "build/catalog.json")
