"""Macademia tagger.

Every post gets four kinds of tag:
  topic   : one or two of ~12 top-level topics (Markets, Economy, Business, Tech, ...)
  sub     : the specific sub-topic under it (Markets > Equities, Tech > AI, Sport > Cricket, ...)
  region  : where it is about (India, US, UK, Europe, China, Middle East, ...)
  ents    : named companies, institutions and places in the headline (Nvidia, RBI, OpenAI, ...)
  genre   : what kind of piece it is (Breaking, Explainer, Analysis, Interview, Review, Documentary, ...)

Rule-based by default. If ANTHROPIC_API_KEY is set, Claude tags new posts instead (cached by post id).
"""
import json, os, re, subprocess

TAXONOMY = {
    "Markets": {"Equities": r"stocks?|shares|equit(y|ies)|sensex|nifty|s&p|nasdaq|dow|rally|sell-?off|bull|bear market|stock market",
                "Rates & bonds": r"bonds?|yields?|treasur(y|ies)|rate (cut|hike)s?|interest rates?",
                "Currencies": r"rupee|dollar|euro|yen|yuan|currenc(y|ies)|forex",
                "Commodities": r"oil prices?|crude|gold|silver|copper|commodit(y|ies)|opec",
                "Crypto": r"crypto|bitcoin|ethereum|stablecoins?|blockchain",
                "IPOs": r"ipos?|listing|goes public|public offering",
                "Earnings": r"earnings|quarterly results|q[1-4] results|profit (rose|fell|jumps|falls)|revenue (rose|fell)"},
    "Economy": {"Inflation": r"inflation|prices rise|cost of living|cpi",
                "Jobs": r"jobs?|unemployment|layoffs?|hiring|labou?r market|workers",
                "Central banks": r"federal reserve|the fed|rbi|reserve bank|ecb|bank of england|central bank|monetary policy|powell",
                "Trade & tariffs": r"tariffs?|trade (war|deal|talks)|exports?|imports?|wto",
                "Growth": r"gdp|recession|economy|economic growth|slowdown",
                "Housing": r"housing|home prices|mortgages?|rent(s|al)?\b"},
    "Business": {"Startups & VC": r"startups?|venture capital|vc|funding round|series [a-e]|unicorn|founders?|raises \$",
                 "Deals & M&A": r"acquisition|acquires?|merger|buyout|takeover|deal to buy|stake",
                 "Leadership": r"ceo|chief executive|boardroom|succession|steps down|resigns",
                 "Retail & consumer": r"retail|consumer|brands?|e-?commerce|quick commerce|shopping|fmcg",
                 "Banking & fintech": r"banks?|banking|fintech|payments?|upi|lending|loans?",
                 "Energy": r"energy|oil compan|power plant|electricity|utilities|solar|renewable",
                 "Aviation": r"airlines?|aviation|boeing|airbus|flights?|airport",
                 "Media": r"media|newspaper|streaming|netflix|disney|broadcast"},
    "Tech": {"AI": r"ai|a\.i\.|artificial intelligence|chatgpt|openai|anthropic|claude|gemini|llms?|chatbots?|agents?|machine learning|deepfakes?",
             "Chips": r"chips?|semiconductors?|nvidia|tsmc|intel|amd|qualcomm|gpu",
             "Big Tech": r"apple|google|alphabet|microsoft|amazon|meta|facebook|instagram|whatsapp|tesla|x corp",
             "Cybersecurity": r"hack(s|ed|ers|ing)?|breach|cyber|ransomware|malware|data leak|scam",
             "Gadgets": r"iphone|android|smartphone|laptop|pixel|galaxy|gadget|headphones|watch",
             "Social media": r"social media|tiktok|youtube|mastodon|bluesky|threads|influencers?",
             "Software": r"software|app\b|apps|cloud|saas|developer|open source|xbox|playstation|gaming"},
    "Politics": {"Elections": r"elections?|polls?|voters?|voting|ballot|campaign|candidate",
                 "Policy & law": r"bill|law|court|supreme court|judge|ruling|regulat(or|ion)|policy|ban|parliament|congress|senate|lok sabha|rajya sabha|delimitation",
                 "Government": r"government|minister|prime minister|president|cabinet|white house|modi|trump|starmer"},
    "World": {"Conflict": r"war|strikes?|missiles?|troops|military|ceasefire|attack|hamas|hezbollah|gaza|ukraine|russia|navy|seized|drone",
              "Diplomacy": r"summit|talks|diplomat|sanctions|treaty|g20|g7|un\b|united nations|nato",
              "Disasters": r"earthquake|floods?|cyclone|hurricane|wildfire|storm|tsunami|landslide|crash kills|dead in",
              "Migration": r"migrants?|refugees?|asylum|immigration|deport"},
    "Science": {"Space": r"space|nasa|isro|spacex|rocket|moon|mars|galaxy|milky way|stars?|astronaut|telescope|vomit comet",
                "Physics & maths": r"physics|quantum|cryptography|mathemat|particle",
                "Biology": r"biology|dna|genes?|evolution|species|cells?|brain"},
    "Health": {"Medicine": r"cancer|vaccine|drug|disease|hospital|doctors?|surgery|treatment|fda|hiv|virus",
               "Wellness": r"diet|fitness|sleep|stress|mental health|nutrition|weight loss|obesity|assistance dogs"},
    "Climate & nature": {"Climate": r"climate|emissions|carbon|net zero|global warming|cop\d+|heatwave|heat",
                         "Wildlife & nature": r"wildlife|animals?|ocean|forest|sharks?|birds?|whales?|tigers?|elephants?|national park|nature|reef"},
    "Culture": {"Film & TV": r"film|movie|tv|series|oscars?|bollywood|hollywood|netflix|actor|actress",
                "Music": r"music|album|singer|concert|songs?",
                "Books & ideas": r"books?|novel|author|essay|philosoph|history",
                "Food & travel": r"food|restaurant|chef|recipe|travel|tourism|hotel"},
    "Sport": {"Cricket": r"cricket|ipl|test match|odi|t20|bcci",
              "Football": r"football|soccer|premier league|fifa|world cup|champions league|la liga",
              "Tennis": r"tennis|wimbledon|us open|grand slam",
              "Motorsport": r"f1|formula 1|grand prix|motogp|nascar",
              "Combat sports": r"boxing|ufc|mma|wrestling"},
    "Autos": {"EVs": r"\bevs?\b|electric (car|vehicle)s?|battery cars?|tesla|byd",
              "Cars & reviews": r"car|cars|supercar|first drive|test track|horsepower|hp|porsche|ferrari|lamborghini|hennessey|bmw|mercedes"},
}
REGIONS = {"India": r"india|indian|delhi|mumbai|bengaluru|bangalore|kolkata|chennai|hyderabad|modi|bjp|congress party|rbi|sebi|sensex|nifty|isro|rupee|bihar|kerala|lok sabha|rajya sabha|mahua",
           "US": r"u\.s\.|us\b|america|american|trump|washington|white house|wall street|federal reserve|new york|california|texas",
           "UK": r"uk\b|britain|british|london|england|scotland|starmer|bank of england",
           "Europe": r"europe|european|eu\b|germany|france|spain|italy|brussels|ecb",
           "China": r"china|chinese|beijing|xi jinping|taiwan|hong kong",
           "Middle East": r"gaza|israel|iran|saudi|uae|dubai|syria|lebanon|hormuz|middle east|west bank|qatar",
           "Russia & Ukraine": r"russia|russian|ukraine|ukrainian|kremlin|putin|zelensky",
           "Asia": r"japan|korea|pakistan|bangladesh|sri lanka|indonesia|singapore|asia",
           "Africa": r"africa|nigeria|kenya|south africa|ethiopia|egypt",
           "Latin America": r"brazil|mexico|argentina|venezuela|colombia|latin america"}
ENTITIES = ["Nvidia", "Apple", "Google", "Alphabet", "Microsoft", "Amazon", "Meta", "Tesla", "OpenAI", "Anthropic", "xAI", "TSMC",
            "Intel", "AMD", "Samsung", "Netflix", "Disney", "Boeing", "Airbus", "Reliance", "Tata", "Infosys", "TCS", "Wipro",
            "Adani", "HDFC", "ICICI", "SBI", "Zomato", "Swiggy", "Zepto", "Flipkart", "Paytm", "Ola", "Byju's", "Nykaa",
            "Berkshire", "JPMorgan", "Goldman Sachs", "BlackRock", "SoftBank", "Uber", "Airbnb", "Spotify", "TikTok", "ByteDance",
            "Alibaba", "Tencent", "BYD", "Huawei", "Xbox", "PlayStation", "Instagram", "WhatsApp", "YouTube", "Mastodon",
            "Fed", "RBI", "SEBI", "ECB", "IMF", "World Bank", "WTO", "NATO", "UN", "EU", "OPEC", "NASA", "ISRO", "SpaceX", "FDA",
            "Supreme Court", "Parliament", "Congress", "Senate", "BJP", "BCCI", "IPL", "FIFA", "Premier League",
            "Warren Buffett", "Elon Musk", "Sam Altman", "Jensen Huang", "Narendra Modi", "Donald Trump", "Xi Jinping",
            "Gaza", "Ukraine", "Iran", "Israel", "Taiwan", "Pakistan", "Strait of Hormuz"]
GENRES = [("Live", r"\blive\b|live updates|as it happened"),
          ("Breaking", r"breaking|just in"),
          ("Explainer", r"explained|explainer|how to|how does|why |what is|what are|the truth about|understanding|what you need to know"),
          ("Interview", r"interview|exclusive|in conversation|speaks to|sits down with|q&a"),
          ("Review", r"review|first drive|tested|\bvs\.?\b|hands-on|test track|compared"),
          ("Analysis", r"analysis|opinion|essay|deep dive|lessons|learn from|outlook|forecast|the case for|why .* matters"),
          ("Documentary", r"documentary|full episode|inside the|the story of|the rise and fall"),
          ("Data", r"chart|charts|data shows|in numbers|by the numbers|statistics")]
KIND_GENRE = {"newsletter": "Analysis", "podcast": "Conversation", "short": "Quick take", "video": "Report", "article": "News"}
CAT_TOPIC = {"Nature": ("Climate & nature", "Wildlife & nature"), "Auto": ("Autos", "Cars & reviews"), "Markets": ("Markets", None),
             "Business": ("Business", None), "Tech": ("Tech", None), "Startups": ("Business", "Startups & VC"),
             "Explainers": (None, None), "Magazine": (None, None)}

_SUB = [(t, s, re.compile(r"\b(?:" + rx + r")\b", re.I)) for t, subs in TAXONOMY.items() for s, rx in subs.items()]
_REG = [(r, re.compile(r"\b(?:" + rx + r")", re.I)) for r, rx in REGIONS.items()]
_ENT = [(e, re.compile(r"(?<![A-Za-z])" + re.escape(e) + r"(?![A-Za-z])", re.I if len(e) > 4 else 0)) for e in ENTITIES]
_GEN = [(g, re.compile(rx, re.I)) for g, rx in GENRES]


def rule_tags(x, pub_cat):
    head, body = x["title"], x["title"] + " " + x.get("desc", "")[:240]
    scored = {}
    for t, s, rx in _SUB:
        h = len(rx.findall(head)) * 3 + len(rx.findall(body))
        if h:
            scored[(t, s)] = scored.get((t, s), 0) + h
    best = sorted(scored.items(), key=lambda kv: -kv[1])
    topics, subs = [], []
    for (t, s), _ in best:
        if t not in topics and len(topics) < 2:
            topics.append(t)
            subs.append(s)
    if not topics:
        t, s = CAT_TOPIC.get(pub_cat, (None, None))
        if t:
            topics, subs = [t], [s] if s else []
    region = next((r for r, rx in _REG if rx.search(head)), None) or next((r for r, rx in _REG if rx.search(body)), None)
    ents = []
    for e, rx in _ENT:
        if rx.search(head) and e not in ents:
            ents.append(e)
    genre = next((g for g, rx in _GEN if rx.search(head)), KIND_GENRE[x["kind"]])
    return {"topics": topics or ["World"], "subs": [s for s in subs if s], "region": region, "ents": ents[:3], "genre": genre}


ALL_TOPICS = list(TAXONOMY)
ALL_SUBS = {t: list(s) for t, s in TAXONOMY.items()}


def llm_tags(batch, key, model="claude-haiku-5-5"):
    """batch: list of (id, title, desc, publisher). Returns {id: tags} or {} on failure."""
    lines = "\n".join(f'{i}\t{p}\t{t}\t{(d or "")[:160]}' for i, t, d, p in batch)
    prompt = ("Tag each news/media post for a feed app. Use ONLY these topics and sub-topics:\n" + json.dumps(ALL_SUBS) +
              "\nRegions: " + ", ".join(REGIONS) + ", Global.\nGenres: Live, Breaking, News, Explainer, Analysis, Interview, Review, "
              "Documentary, Data, Report, Conversation, Quick take.\nFor each post return 1-2 topics with matching sub-topics, one region, "
              "up to 3 named entities from the headline (companies, institutions, people, places; proper names only), and one genre.\n"
              'Reply with JSON only: {"<id>": {"topics": [...], "subs": [...], "region": "...", "ents": [...], "genre": "..."}}\n\n'
              "Posts (id, publisher, headline, description):\n" + lines)
    body = json.dumps({"model": model, "max_tokens": 4000, "messages": [{"role": "user", "content": prompt}]})
    r = subprocess.run(["curl", "-s", "-m", "90", "https://api.anthropic.com/v1/messages", "-H", "content-type: application/json",
                        "-H", "x-api-key: " + key, "-H", "anthropic-version: 2023-06-01", "-d", body], capture_output=True, text=True)
    try:
        txt = json.loads(r.stdout)["content"][0]["text"]
        txt = txt[txt.index("{"):txt.rindex("}") + 1]
        out = json.loads(txt)
    except Exception:
        return {}
    clean = {}
    for i, v in out.items():
        tps = [t for t in v.get("topics", []) if t in TAXONOMY][:2]
        sbs = [s for s in v.get("subs", []) if any(s in ALL_SUBS[t] for t in tps)][:2]
        if not tps:
            continue
        clean[i] = {"topics": tps, "subs": sbs, "region": v.get("region") if v.get("region") in REGIONS else None,
                    "ents": [str(e)[:40] for e in v.get("ents", [])][:3], "genre": str(v.get("genre") or "News")[:20]}
    return clean


def tag_all(items, pub_cats, cache_path):
    """Rule tags for everything; Claude tags (cached) when ANTHROPIC_API_KEY is set."""
    for x in items:
        x.update(rule_tags(x, pub_cats.get(x["pub"], "")))
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key:
        return "rules"
    try:
        cache = json.load(open(cache_path))
    except Exception:
        cache = {}
    todo = [x for x in items if x["id"] not in cache]
    from concurrent.futures import ThreadPoolExecutor
    batches = [todo[i:i + 40] for i in range(0, len(todo), 40)][:60]
    with ThreadPoolExecutor(6) as ex:
        for res in ex.map(lambda b: llm_tags([(x["id"], x["title"], x.get("desc"), pub_cats.get(x["pub"], "")) for x in b], key), batches):
            cache.update(res)
    for x in items:
        if x["id"] in cache:
            x.update(cache[x["id"]])
    live = {x["id"] for x in items}
    json.dump({k: v for k, v in cache.items() if k in live}, open(cache_path, "w"))
    return f"claude ({len(todo)} new)"
