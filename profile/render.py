#!/usr/bin/env python3
"""Render every animated SVG card of the GitHub profile README into profile/cards/.

Env:  GITHUB_TOKEN  – GraphQL access (falls back to clearly labelled sample data)
      STATIC=1      – render the final frame only (no CSS / SMIL animation)
"""
import base64, datetime as dt, io, json, math, os, random, re, sys, urllib.request

from fontTools.ttLib import TTFont
from fontTools import subset as ftsubset
from PIL import Image

ROOT = os.path.dirname(os.path.abspath(__file__))
CARDS = os.path.join(ROOT, "cards")
FONTS = os.path.join(ROOT, "fonts")
CFG = json.load(open(os.path.join(ROOT, "config.json"), encoding="utf-8"))
USER = CFG["username"]
TOKEN = os.environ.get("GITHUB_TOKEN", "")
STATIC = os.environ.get("STATIC") == "1"

BG, BORDER, TEXT, MUTED = "#0F1012", "#26292E", "#F3EEE6", "#A29C94"
TANG, BUTTER, SAGE, BLUSH = "#FF8A3D", "#FFD45C", "#8FD694", "#FF9EB1"
HEAT = ["#1C1E22", "#2E4429", "#4C7A38", "#8FD694", "#FFD45C", "#FF8A3D"]
ACCENTS = [TANG, BUTTER, SAGE, BLUSH]
W, HALF = 1280, 630


# ───────────────────────────── helpers ─────────────────────────────
def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def rgb(h):
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def hexc(c):
    return "#%02X%02X%02X" % tuple(max(0, min(255, round(v))) for v in c)


def mix(a, b, t):
    a, b = rgb(a), rgb(b)
    return hexc([a[i] + (b[i] - a[i]) * t for i in range(3)])


def lum(h):
    r, g, b = [v / 255 for v in rgb(h)]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def on_cream(h):
    """Brand colour readable on a cream ball: darken very light colours."""
    return mix(h, "#000000", 0.45) if lum(h) > 0.62 else h


def fmt(n):
    return f"{n:,}"


def http(url, data=None, headers=None, timeout=25):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "profile-cards", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def log(*a):
    print("[render]", *a, file=sys.stderr)


# ───────────────────────────── fonts ─────────────────────────────
FONT_SRC = {  # key: (fontsource package, weight, local fallback)
    "B5": ("bricolage-grotesque", 500, "/usr/share/fonts/truetype/google-fonts/Poppins-Medium.ttf"),
    "B7": ("bricolage-grotesque", 700, "/usr/share/fonts/truetype/google-fonts/Poppins-Bold.ttf"),
    "B8": ("bricolage-grotesque", 800, "/usr/share/fonts/truetype/google-fonts/Poppins-Bold.ttf"),
    "FM": ("fragment-mono", 400, "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"),
}


class Font:
    def __init__(self, key):
        pkg, wt, fallback = FONT_SRC[key]
        os.makedirs(FONTS, exist_ok=True)
        path = os.path.join(FONTS, f"{pkg}-{wt}.woff")
        if not os.path.exists(path):
            try:
                data = http(f"https://cdn.jsdelivr.net/npm/@fontsource/{pkg}/files/{pkg}-latin-{wt}-normal.woff")
                open(path, "wb").write(data)
            except Exception as e:  # offline: local stand-in so layout still works
                log(f"font {pkg} {wt} unavailable ({e.__class__.__name__}); using {os.path.basename(fallback)}")
                path = fallback
        self.path = path
        self.tt = TTFont(path)
        self.cmap = self.tt.getBestCmap()
        self.hmtx = self.tt["hmtx"].metrics
        self.upm = self.tt["head"].unitsPerEm
        self.notdef = self.hmtx.get(".notdef", (self.upm // 2, 0))[0]

    def width(self, text, size):
        tot = 0
        for ch in text:
            g = self.cmap.get(ord(ch))
            tot += self.hmtx[g][0] if g else self.notdef
        return tot * size / self.upm

    def woff_b64(self, chars):
        f = TTFont(self.path)
        opts = ftsubset.Options()
        opts.flavor = "woff"
        opts.layout_features = ["kern", "liga"]
        opts.name_IDs = []
        opts.notdef_outline = True
        sub = ftsubset.Subsetter(opts)
        sub.populate(text="".join(sorted(chars)) or " ")
        sub.subset(f)
        buf = io.BytesIO()
        f.save(buf)
        return base64.b64encode(buf.getvalue()).decode()


_FONTS = {}


def font(key):
    if key not in _FONTS:
        _FONTS[key] = Font(key)
    return _FONTS[key]


def tw(text, key, size):
    return font(key).width(text, size)


def fit(text, key, size, maxw):
    while size > 8 and tw(text, key, size) > maxw:
        size -= 1
    return size


def wrap(text, key, size, maxw):
    lines, cur = [], ""
    for w_ in text.split():
        t = (cur + " " + w_).strip()
        if tw(t, key, size) <= maxw or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w_
    if cur:
        lines.append(cur)
    return lines


# ───────────────────────────── icons ─────────────────────────────
ICON_FILE = os.path.join(ROOT, "icons.json")
ICONS = json.load(open(ICON_FILE, encoding="utf-8")) if os.path.exists(ICON_FILE) else {}


def ensure_icons(slugs):
    changed = False
    for s in sorted(set(slugs)):
        if s in ICONS:
            continue
        try:
            svg = http(f"https://cdn.jsdelivr.net/npm/simple-icons@13/icons/{s}.svg").decode()
            ICONS[s] = re.search(r' d="([^"]+)"', svg).group(1)
        except Exception:
            ICONS[s] = None  # not in simple-icons (or offline): drawn as a monogram
        changed = True
    if changed and any(v for v in ICONS.values()):
        json.dump({k: v for k, v in ICONS.items() if v}, open(ICON_FILE, "w"), indent=1, sort_keys=True)


def monogram(label):
    words = re.findall(r"[A-Za-z0-9]+", label)
    if len(words) >= 2:
        return (words[0][0] + words[1][0]).upper()
    return label[:2].title() if len(label) > 2 else label


# ───────────────────────────── card builder ─────────────────────────────
class Card:
    def __init__(self, name, w, h, frame=True, sample=False):
        self.name, self.w, self.h = name, w, h
        self.frame, self.sample = frame, sample
        self.parts, self.defs, self.css = [], [], []
        self.used = {k: set() for k in FONT_SRC}
        self._icons = {}

    def add(self, s):
        self.parts.append(s)

    def text(self, x, y, s, f="B7", size=16, fill=TEXT, anchor="start", extra=""):
        self.used[f].update(s)
        a = "" if anchor == "start" else f' text-anchor="{anchor}"'
        return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{f}, sans-serif" font-size="{size}" '
                f'fill="{fill}"{a} {extra}>{esc(s)}</text>')

    def icon(self, slug, label=None):
        """Return symbol id for a brand icon (simple-icons path or monogram)."""
        sid = "i-" + re.sub(r"[^a-z0-9]", "", slug)
        if sid not in self._icons:
            d = ICONS.get(slug)
            if d:
                self.defs.append(f'<symbol id="{sid}" viewBox="0 0 24 24"><path d="{d}"/></symbol>')
            else:
                m = monogram(label or slug)
                self.used["B8"].update(m)
                fs = 13 if len(m) == 2 else 16
                self.defs.append(
                    f'<symbol id="{sid}" viewBox="0 0 24 24"><rect x="1" y="1" width="22" height="22" rx="6" '
                    f'fill="none" stroke="currentColor" stroke-width="2"/><text x="12" y="{12 + fs * 0.36:.1f}" '
                    f'text-anchor="middle" font-family="B8, sans-serif" font-size="{fs}" fill="currentColor">{esc(m)}</text></symbol>')
            self._icons[sid] = True
        return sid

    def use_icon(self, slug, x, y, size, color, label=None):
        sid = self.icon(slug, label)
        return f'<use href="#{sid}" x="{x:.1f}" y="{y:.1f}" width="{size}" height="{size}" fill="{color}" color="{color}"/>'

    def sample_tag(self, x=None, y=None):
        if not self.sample:
            return
        t = "sample data"
        x = self.w - 24 if x is None else x
        y = 30 if y is None else y
        wdt = tw(t, "FM", 11) + 16
        self.add(f'<rect x="{x - wdt:.1f}" y="{y - 14}" width="{wdt:.1f}" height="20" rx="10" fill="none" '
                 f'stroke="{MUTED}" stroke-dasharray="3 3"/>' + self.text(x - wdt / 2, y, t, "FM", 11, MUTED, "middle"))

    def render(self):
        faces = []
        for k, chars in self.used.items():
            if chars:
                faces.append(f'@font-face{{font-family:"{k}";src:url(data:font/woff;base64,{font(k).woff_b64(chars)}) format("woff");}}')
        base = (".fb{transform-box:fill-box;transform-origin:center}"
                ".fbb{transform-box:fill-box;transform-origin:50% 100%}"
                ".fbl{transform-box:fill-box;transform-origin:0% 50%}"
                "@media (prefers-reduced-motion: reduce){*{animation:none!important}}")
        if STATIC:
            base += "*{animation:none!important}.smil-only,.shine,.scan{display:none}"
        style = "".join(faces) + base + "".join(self.css)
        body = "".join(self.parts)
        if self.frame:
            body = (f'<rect x="0.5" y="0.5" width="{self.w - 1}" height="{self.h - 1}" rx="18" fill="{BG}" '
                    f'stroke="{BORDER}"/>') + body
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
               f'width="{self.w}" height="{self.h}" viewBox="0 0 {self.w} {self.h}" role="img" aria-label="{esc(self.name)}">'
               f'<style>{style}</style><defs>{"".join(self.defs)}</defs>{body}</svg>')
        if STATIC:
            svg = re.sub(r"<animate(Transform|Motion)?\b[^>]*/>", "", svg)
        os.makedirs(CARDS, exist_ok=True)
        open(os.path.join(CARDS, self.name + ".svg"), "w", encoding="utf-8").write(svg)
        log(f"{self.name}.svg  {len(svg) / 1024:.0f} KB")


# ───────────────────────────── data ─────────────────────────────
GQL = """query($login:String!,$from:DateTime,$to:DateTime){user(login:$login){name createdAt avatarUrl(size:400)
followers{totalCount} pullRequests{totalCount} issues{totalCount}
repositoriesContributedTo(contributionTypes:[COMMIT,PULL_REQUEST,ISSUE,REPOSITORY]){totalCount}
repositories(ownerAffiliations:OWNER,first:100,isFork:false){totalCount nodes{stargazerCount
 languages(first:10,orderBy:{field:SIZE,direction:DESC}){edges{size node{name color}}}}}
contributionsCollection(from:$from,to:$to){totalCommitContributions restrictedContributionsCount
 contributionCalendar{totalContributions weeks{contributionDays{date contributionCount}}}}}}"""


def gql(variables):
    body = json.dumps({"query": GQL, "variables": variables}).encode()
    r = json.loads(http("https://api.github.com/graphql", body, {"Authorization": f"bearer {TOKEN}"}))
    if "errors" in r:
        raise RuntimeError(r["errors"])
    return r["data"]["user"]


def sample_data():
    rnd = random.Random(7)
    today = dt.date.today()
    start = today - dt.timedelta(days=today.weekday() + 1 + 52 * 7)  # a Sunday
    days = []
    d = dt.date(2023, 1, 1)
    while d <= today:
        base = 0.35 + 0.5 * (d > today - dt.timedelta(days=240))
        c = 0 if rnd.random() > base else int(rnd.expovariate(0.28)) + 1
        if d.weekday() >= 5 and rnd.random() < 0.5:
            c = 0
        days.append((d, c))
        d += dt.timedelta(days=1)
    for i in range(1, 13):  # a healthy current streak
        dd = today - dt.timedelta(days=i - 1)
        days = [(x, max(c, 1 + (i % 4)) if x == dd else c) for x, c in days]
    return {
        "sample": True, "name": CFG["name"], "created": dt.date(2023, 1, 10), "avatar": None,
        "followers": 18, "prs": 24, "issues": 9, "contributed": 6, "repos": 12, "stars": 15,
        "commits": sum(c for x, c in days if x > today - dt.timedelta(days=365)),
        "langs": [("Python", 61.0, "#3572A5"), ("JavaScript", 17.5, "#F1E05A"), ("HTML", 11.2, "#E34C26"),
                  ("CSS", 6.3, "#563D7C"), ("Jupyter Notebook", 4.0, "#DA5B0B")],
        "days": days, "cal_start": start,
    }


def fetch_data():
    if not TOKEN:
        log("no GITHUB_TOKEN: using sample data")
        return sample_data()
    try:
        today = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
        u = gql({"login": USER})
        created = dt.datetime.fromisoformat(u["createdAt"].replace("Z", ""))
        days = {}
        y = created.year
        while y <= today.year:
            f = max(dt.datetime(y, 1, 1), created)
            t = min(dt.datetime(y, 12, 31, 23, 59, 59), today)
            cc = gql({"login": USER, "from": f.isoformat() + "Z", "to": t.isoformat() + "Z"})["contributionsCollection"]
            for wk in cc["contributionCalendar"]["weeks"]:
                for dd in wk["contributionDays"]:
                    days[dt.date.fromisoformat(dd["date"])] = dd["contributionCount"]
            y += 1
        langs = {}
        for n in u["repositories"]["nodes"]:
            for e in n["languages"]["edges"]:
                k = e["node"]["name"]
                langs.setdefault(k, [0, e["node"]["color"] or MUTED])[0] += e["size"]
        tot = sum(v[0] for v in langs.values()) or 1
        lang_list = sorted(((k, v[0] * 100 / tot, v[1]) for k, v in langs.items()), key=lambda x: -x[1])
        cc = u["contributionsCollection"]
        dlist = sorted(days.items())
        tday = dt.date.today()
        return {
            "sample": False, "name": u["name"] or CFG["name"], "created": created.date(),
            "avatar": u["avatarUrl"], "followers": u["followers"]["totalCount"],
            "prs": u["pullRequests"]["totalCount"], "issues": u["issues"]["totalCount"],
            "contributed": u["repositoriesContributedTo"]["totalCount"],
            "repos": u["repositories"]["totalCount"],
            "stars": sum(n["stargazerCount"] for n in u["repositories"]["nodes"]),
            "commits": cc["totalCommitContributions"] + cc["restrictedContributionsCount"],
            "langs": lang_list, "days": [(d, c) for d, c in dlist if d <= tday],
            "cal_start": tday - dt.timedelta(days=tday.weekday() + 1 + 52 * 7),
        }
    except Exception as e:
        log("GitHub API failed, using sample data:", e)
        return sample_data()


def fetch_achievements():
    try:
        html = http(f"https://github.com/{USER}?tab=achievements").decode("utf-8", "ignore")
        out = []
        for m in re.finditer(r'alt="Achievement: ([^"]+)"', html):
            name = m.group(1).strip()
            if any(name == o[0] for o in out):
                continue
            tail = html[m.end():m.end() + 900]
            tier = re.search(r"achievement-tier-label[^>]*>\s*x(\d)", tail)
            out.append((name, int(tier.group(1)) if tier else 1))
        if out:
            return out, False
    except Exception as e:
        log("achievements scrape failed:", e.__class__.__name__)
    return [("Pull Shark", 2), ("YOLO", 1), ("Quickdraw", 1), ("Pair Extraordinaire", 1), ("Starstruck", 1),
            ("Galaxy Brain", 1)], True


def fetch_leetcode():
    lc = CFG["leetcode"]
    if lc.get("username"):
        q = {"query": """query($u:String!){allQuestionsCount{difficulty count}
matchedUser(username:$u){profile{ranking} submitStatsGlobal{acSubmissionNum{difficulty count}}}
userContestRanking(username:$u){rating}}""", "variables": {"u": lc["username"]}}
        try:
            r = json.loads(http("https://leetcode.com/graphql", json.dumps(q).encode(),
                                {"Content-Type": "application/json", "Referer": "https://leetcode.com"}))["data"]
            tot = {x["difficulty"]: x["count"] for x in r["allQuestionsCount"]}
            ac = {x["difficulty"]: x["count"] for x in r["matchedUser"]["submitStatsGlobal"]["acSubmissionNum"]}
            rating = (r.get("userContestRanking") or {}).get("rating")
            return {"solved": ac["All"], "total": tot["All"], "easy": [ac["Easy"], tot["Easy"]],
                    "medium": [ac["Medium"], tot["Medium"]], "hard": [ac["Hard"], tot["Hard"]],
                    "rating": round(rating) if rating else None,
                    "ranking": r["matchedUser"]["profile"]["ranking"], "sample": False}
        except Exception as e:
            log("leetcode fetch failed:", e)
    return {**lc["sample"], "sample": True}


def avatar_image(url):
    if url:
        try:
            return Image.open(io.BytesIO(http(url))).convert("RGB")
        except Exception as e:
            log("avatar fetch failed:", e)
    p = os.path.join(ROOT, "avatar.png")
    if os.path.exists(p):
        return Image.open(p).convert("RGB")
    img = Image.new("RGB", (64, 64))
    for y in range(64):
        for x in range(64):
            img.putpixel((x, y), rgb(mix(TANG, SAGE, (x + y) / 128)))
    return img


def square(img, size):
    w_, h_ = img.size
    s = min(w_, h_)
    top = 0 if h_ > w_ else (h_ - s) // 2  # portraits: keep the face
    return img.crop(((w_ - s) // 2, top, (w_ - s) // 2 + s, top + s)).resize((size, size), Image.LANCZOS)


def img_b64(img, q=86):
    b = io.BytesIO()
    img.save(b, "JPEG", quality=q)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()


def heat(c, mx):
    if c <= 0:
        return HEAT[0]
    return HEAT[min(5, 1 + int(4.999 * (c / max(1, mx)) ** 0.6))]


def streaks(days):
    days = sorted(days)
    longest = (0, None, None)
    run, rs = 0, None
    for d, c in days:
        if c > 0:
            if run == 0:
                rs = d
            run += 1
            if run > longest[0]:
                longest = (run, rs, d)
        else:
            run = 0
    today = dt.date.today()
    dmap = dict(days)
    d = today if dmap.get(today, 0) > 0 else today - dt.timedelta(days=1)
    cur_end, n = d, 0
    while dmap.get(d, 0) > 0:
        n += 1
        d -= dt.timedelta(days=1)
    cur = (n, d + dt.timedelta(days=1), cur_end)
    return cur, longest


def dfmt(d, year=True):
    return d.strftime("%b %-d, %Y") if year else d.strftime("%b %-d")


# ───────────────────────────── cards ─────────────────────────────
def kf(name, frames):
    return f"@keyframes {name}{{" + "".join(f"{p}%{{{v}}}" for p, v in frames) + "}"


def card_header(D, photo):
    c = Card("01-header", W, 440, sample=D["sample"])
    cx, cy, R = 230, 220, 128
    # tiles
    N = 24
    small = square(photo, N)
    big = square(photo, 2 * R)
    ts = 2 * R / N
    rnd = random.Random(3)
    tiles = []
    for j in range(N):
        for i in range(N):
            x = cx - R + i * ts
            y = cy - R + j * ts
            if math.hypot(x + ts / 2 - cx, y + ts / 2 - cy) > R + ts * 0.2:
                continue
            col = hexc(small.getpixel((i, j)))
            ang = rnd.uniform(0, 2 * math.pi)
            dist = rnd.uniform(160, 420)
            tiles.append(f'<rect class="tile fb" x="{x:.1f}" y="{y:.1f}" width="{ts + .6:.1f}" height="{ts + .6:.1f}" '
                         f'fill="{col}" style="--dx:{math.cos(ang) * dist:.0f}px;--dy:{math.sin(ang) * dist:.0f}px;'
                         f'--r:{rnd.uniform(-200, 200):.0f}deg;animation-delay:{rnd.uniform(0, .9):.2f}s"/>')
    c.defs.append(f'<clipPath id="av"><circle cx="{cx}" cy="{cy}" r="{R}"/></clipPath>')
    c.defs.append('<linearGradient id="ring" x1="0" y1="0" x2="1" y2="1">'
                  f'<stop offset="0" stop-color="{TANG}"/><stop offset=".5" stop-color="{BUTTER}"/><stop offset="1" stop-color="{SAGE}"/></linearGradient>')
    c.defs.append('<linearGradient id="scan" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/>'
                  '<stop offset=".5" stop-color="#fff" stop-opacity=".45"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>')
    c.css += [
        ".tile{animation:tile 14s cubic-bezier(.2,.8,.2,1) infinite both}",
        kf("tile", [(0, "transform:translate(var(--dx),var(--dy)) rotate(var(--r));opacity:0"),
                    (18, "transform:none;opacity:1"), (84, "transform:none;opacity:1"),
                    (98, "transform:translate(var(--dx),var(--dy)) rotate(var(--r));opacity:0"),
                    (100, "transform:translate(var(--dx),var(--dy)) rotate(var(--r));opacity:0")]),
        ".photo{animation:photo 14s ease-in-out infinite}",
        kf("photo", [(0, "opacity:0"), (22, "opacity:0"), (32, "opacity:1"), (76, "opacity:1"), (83, "opacity:0"), (100, "opacity:0")]),
        ".scan{animation:scan 14s linear infinite}",
        kf("scan", [(0, "transform:translateY(-300px)"), (36, "transform:translateY(-300px)"),
                    (48, "transform:translateY(300px)"), (100, "transform:translateY(300px)")]),
        ".spin{animation:spin 12s linear infinite}", kf("spin", [(0, "transform:rotate(0)"), (100, "transform:rotate(360deg)")]),
        ".halo{animation:halo 1.6s cubic-bezier(.2,.8,.2,1) both}", kf("halo", [(0, "transform:scaleY(0);opacity:0"), (100, "transform:none;opacity:1")]),
        ".rise{animation:rise .9s ease-out both}", kf("rise", [(0, "transform:translateY(14px);opacity:0"), (100, "transform:none;opacity:1")]),
        ".blink{animation:blink 1s steps(1) infinite}", kf("blink", [(0, "opacity:1"), (50, "opacity:0"), (100, "opacity:1")]),
    ]
    # halo bars: weekly contributions of the last 52 weeks
    days = dict(D["days"])
    s0 = dt.date.today() - dt.timedelta(days=52 * 7 - 1)
    weeks = [sum(days.get(s0 + dt.timedelta(days=w * 7 + k), 0) for k in range(7)) for w in range(52)]
    mx = max(weeks) or 1
    halo = []
    for i, v in enumerate(weeks):
        a = -math.pi / 2 + i * 2 * math.pi / 52
        r0, ln = 150, 5 + 20 * (v / mx) ** .7
        x1, y1 = cx + r0 * math.cos(a), cy + r0 * math.sin(a)
        x2, y2 = cx + (r0 + ln) * math.cos(a), cy + (r0 + ln) * math.sin(a)
        halo.append(f'<line class="halo" x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{heat(v, mx) if v else "#2A2D33"}" '
                    f'stroke-width="4" stroke-linecap="round" style="transform-origin:{x1:.1f}px {y1:.1f}px;animation-delay:{i * 0.025:.2f}s"/>')
    c.add("".join(halo))
    # orbit
    orb_r = 196
    c.add(f'<circle cx="{cx}" cy="{cy}" r="{orb_r}" fill="none" stroke="{BORDER}" stroke-width="1.5" stroke-dasharray="4 7"/>')
    stack_hex = {s[0]: s[2] for g in CFG["stack"] for s in g["items"]}
    stack_lbl = {s[0]: s[1] for g in CFG["stack"] for s in g["items"]}
    orb = []
    for i, slug in enumerate(CFG["orbit"]):
        a = -math.pi / 2 + i * 2 * math.pi / len(CFG["orbit"])
        x, y = cx + orb_r * math.cos(a), cy + orb_r * math.sin(a)
        colr = stack_hex.get(slug, TEXT)
        colr = colr if lum(colr) > .25 else mix(colr, "#FFFFFF", .55)
        orb.append(f'<g><animateTransform attributeName="transform" type="rotate" from="0 {x:.1f} {y:.1f}" to="-360 {x:.1f} {y:.1f}" dur="48s" repeatCount="indefinite"/>'
                   f'<circle cx="{x:.1f}" cy="{y:.1f}" r="19" fill="#17191C" stroke="{BORDER}"/>'
                   + c.use_icon(slug, x - 10, y - 10, 20, colr, stack_lbl.get(slug)) + "</g>")
    c.add(f'<g><animateTransform attributeName="transform" type="rotate" from="0 {cx} {cy}" to="360 {cx} {cy}" dur="48s" repeatCount="indefinite"/>{"".join(orb)}</g>')
    # ring + avatar
    c.add(f'<circle class="spin" cx="{cx}" cy="{cy}" r="{R + 9}" fill="none" stroke="url(#ring)" stroke-width="4" '
          f'stroke-dasharray="210 30 120 40" stroke-linecap="round" style="transform-origin:{cx}px {cy}px"/>')
    c.add(f'<circle cx="{cx}" cy="{cy}" r="{R}" fill="#17191C"/>')
    c.add(f'<g clip-path="url(#av)">{"".join(tiles)}'
          f'<image class="photo" href="{img_b64(big)}" x="{cx - R}" y="{cy - R}" width="{2 * R}" height="{2 * R}"/>'
          f'<rect class="scan" x="{cx - R}" y="{cy - 30}" width="{2 * R}" height="60" fill="url(#scan)"/></g>')
    # right column
    X = 500
    c.add(c.text(X, 72, "~/github", "FM", 17, SAGE) + c.text(X + tw("~/github ", "FM", 17), 72, "$", "FM", 17, TANG)
          + c.text(X + tw("~/github $ ", "FM", 17), 72, "whoami", "FM", 17, TEXT))
    st = CFG["status"]
    sw = tw(st, "B5", 13) + 40
    bx, by = X + tw("~/github $ whoami", "FM", 17) + 22, 52
    c.add(f'<g class="rise" style="animation-delay:1.2s"><rect x="{bx:.1f}" y="{by}" width="{sw:.0f}" height="28" rx="14" fill="#17191C" stroke="{BORDER}"/>'
          f'<circle cx="{bx + 16:.1f}" cy="{by + 14}" r="5" fill="{SAGE}"><animate attributeName="r" values="5;7;5" dur="2s" repeatCount="indefinite"/></circle>'
          + c.text(bx + 28, by + 19, st, "B5", 13, TEXT) + "</g>")
    ns = fit(D["name"], "B8", 70, W - X - 40)
    c.add(f'<g class="rise">{c.text(X - 3, 150, D["name"], "B8", ns, TEXT)}</g>')
    # typewriter
    roles = CFG["roles"]
    T, n = 16, len(roles)
    seg = 100 / n
    ty = 196
    for i, r in enumerate(roles):
        wdt = tw(r, "FM", 22)
        p0 = i * seg
        typ, hold, dele = seg * .35, seg * .85, seg * .97
        steps = len(r)
        vis = [(0, "opacity:0"), (p0, "opacity:0"), (p0 + .01, "opacity:1"), (p0 + seg - .01, "opacity:1"), (p0 + seg, "opacity:0"), (100, "opacity:0")]
        if i == 0:
            vis = [(0, "opacity:1"), (seg - .01, "opacity:1"), (seg, "opacity:0"), (99.99, "opacity:0"), (100, "opacity:1")]
        rev = [(0, "transform:scaleX(0)"), (p0, f"transform:scaleX(0);animation-timing-function:steps({steps},end)"),
               (p0 + typ, "transform:scaleX(1)"), (p0 + hold, f"transform:scaleX(1);animation-timing-function:steps({steps},end)"),
               (p0 + dele, "transform:scaleX(0)"), (100, "transform:scaleX(0)")]
        cur = [(0, "transform:translateX(0)"), (p0, f"transform:translateX(0);animation-timing-function:steps({steps},end)"),
               (p0 + typ, f"transform:translateX({wdt:.1f}px)"), (p0 + hold, f"transform:translateX({wdt:.1f}px);animation-timing-function:steps({steps},end)"),
               (p0 + dele, "transform:translateX(0)"), (100, "transform:translateX(0)")]
        c.css += [kf(f"rv{i}", vis), kf(f"rr{i}", rev), kf(f"rc{i}", cur),
                  f".rv{i}{{animation:rv{i} {T}s linear infinite;{'opacity:1' if i == 0 else 'opacity:0'}}}"
                  f".rr{i}{{animation:rr{i} {T}s linear infinite}}.rc{i}{{animation:rc{i} {T}s linear infinite;transform:translateX({wdt:.1f}px)}}"]
        c.defs.append(f'<clipPath id="tc{i}"><rect class="rr{i} fbl" x="{X}" y="{ty - 24}" width="{wdt + 2:.1f}" height="32"/></clipPath>')
        c.add(f'<g class="rv{i}"><g clip-path="url(#tc{i})">{c.text(X, ty, r, "FM", 22, BUTTER)}</g>'
              f'<rect class="rc{i}" x="{X + 3}" y="{ty - 20}" width="12" height="25" fill="{TANG}"/></g>')
    # info lines with drawn icons
    lines = [("pin", CFG["location"]), ("cap", CFG["college"]), ("book", CFG["learning"])]
    for k, (ic, t) in enumerate(lines):
        y = 244 + k * 32
        ix, iy = X + 9, y - 6
        if ic == "pin":
            g = (f'<path d="M{ix} {iy + 9} C{ix - 9} {iy - 1} {ix - 7} {iy - 10} {ix} {iy - 10} C{ix + 7} {iy - 10} {ix + 9} {iy - 1} {ix} {iy + 9}Z" fill="{TANG}"/>'
                 f'<circle cx="{ix}" cy="{iy - 3}" r="2.6" fill="{BG}"/>')
        elif ic == "cap":
            g = (f'<path d="M{ix - 10} {iy - 3} L{ix} {iy - 8} L{ix + 10} {iy - 3} L{ix} {iy + 2}Z" fill="{BUTTER}"/>'
                 f'<path d="M{ix - 6} {iy} v5 c4 3 8 3 12 0 v-5" fill="none" stroke="{BUTTER}" stroke-width="2"/>')
        else:
            g = (f'<path d="M{ix - 10} {iy - 7} q5 -2 10 1 q5 -3 10 -1 v14 q-5 -2 -10 1 q-5 -3 -10 -1z" fill="none" stroke="{SAGE}" stroke-width="2" stroke-linejoin="round"/>'
                 f'<line x1="{ix}" y1="{iy - 6}" x2="{ix}" y2="{iy + 8}" stroke="{SAGE}" stroke-width="2"/>')
        fs = fit(t, "B5", 17, W - X - 70)
        c.add(f'<g class="rise" style="animation-delay:{.3 + k * .15:.2f}s">{g}{c.text(X + 30, y, t, "B5", fs, TEXT)}</g>')
    # stats row
    stats = [(D["followers"], "followers"), (D["stars"], "stars"), (D["repos"], "repos"),
             (sum(cn for d, cn in D["days"] if d >= D["cal_start"]), "contributions / yr")]
    x = X
    for k, (v, lbl) in enumerate(stats):
        col = ACCENTS[k]
        blk = c.text(x, 378, fmt(v), "B8", 32, col) + c.text(x, 402, lbl, "FM", 12, MUTED)
        c.add(f'<g class="rise" style="animation-delay:{.8 + k * .12:.2f}s">{blk}</g>')
        x += max(tw(fmt(v), "B8", 32), tw(lbl, "FM", 12)) + 46
    c.sample_tag(W - 24, 36)
    c.render()


def card_chat(photo):
    msgs = []
    for q, a in CFG["chat"]:
        msgs += [("q", q), ("a", a)]
    pad, top = 40, 96
    fs, bh, gap, maxw = 17, 46, 14, 620
    H = top + len(msgs) * (bh + gap) + 24
    c = Card("02-about", W, H)
    c.defs.append(f'<clipPath id="mav"><circle cx="{pad + 22}" cy="48" r="22"/></clipPath>')
    c.add(f'<path d="M1 18 Q1 1 18 1 H{W - 18} Q{W - 1} 1 {W - 1} 18 V80 H1Z" fill="#141518"/><line x1="1" y1="80" x2="{W - 1}" y2="80" stroke="{BORDER}"/>')
    c.add(f'<image href="{img_b64(square(photo, 96))}" x="{pad}" y="26" width="44" height="44" clip-path="url(#mav)"/>'
          f'<circle cx="{pad + 38}" cy="64" r="6" fill="{SAGE}" stroke="#141518" stroke-width="3"/>')
    c.add(c.text(pad + 60, 44, CFG["name"].split()[0] + " " + CFG["name"].split()[1], "B7", 19, TEXT))
    c.add(c.text(pad + 60, 66, "online · usually replies in a commit", "FM", 13, SAGE))
    for k, col in enumerate([MUTED, MUTED, MUTED]):
        c.add(f'<circle cx="{W - pad - k * 22}" cy="48" r="4" fill="{col}"/>')
    T = 22.0
    c.css += [".dot{animation:dot 1s ease-in-out infinite}",
              kf("dot", [(0, "transform:translateY(0)"), (30, "transform:translateY(-5px)"), (60, "transform:translateY(0)"), (100, "transform:translateY(0)")])]
    for k, (who, t) in enumerate(msgs):
        y = top + k * (bh + gap)
        s = fs if tw(t, "B5", fs) <= maxw - 36 else fit(t, "B5", fs, maxw - 36)
        bw = tw(t, "B5", s) + 36
        left = who == "q"
        x = pad if left else W - pad - bw
        fill, tc = ("#26292E", TEXT) if left else (TANG, BG)
        t_show = 1.2 + k * min(2.3, 18.4 / max(1, len(msgs) - 1))
        p_show, p_type = t_show / T * 100, (t_show - 1.1) / T * 100
        c.css += [kf(f"m{k}", [(0, "opacity:0;transform:translateY(10px) scale(.96)"), (p_show, "opacity:0;transform:translateY(10px) scale(.96)"),
                               (p_show + 2, "opacity:1;transform:none"), (94, "opacity:1;transform:none"), (98, "opacity:0;transform:none"), (100, "opacity:0")]),
                  kf(f"t{k}", [(0, "opacity:0"), (p_type, "opacity:0"), (p_type + .5, "opacity:1"), (p_show - .2, "opacity:1"), (p_show, "opacity:0"), (100, "opacity:0")]),
                  f".m{k}{{animation:m{k} {T}s ease-out infinite}}.t{k}{{animation:t{k} {T}s linear infinite;opacity:0}}"]
        tail = (f'<path d="M{x + 2} {y + bh - 2} l-8 6 l14 -4z" fill="{fill}"/>' if left else
                f'<path d="M{x + bw - 2} {y + bh - 2} l8 6 l-14 -4z" fill="{fill}"/>')
        c.add(f'<g class="m{k} fb">{tail}<rect x="{x:.1f}" y="{y}" width="{bw:.1f}" height="{bh}" rx="20" fill="{fill}"/>'
              + c.text(x + 18, y + bh / 2 + s * .35, t, "B5", s, tc) + "</g>")
        ix = pad if left else W - pad - 70
        dots = "".join(f'<circle class="dot" cx="{ix + 20 + j * 15}" cy="{y + bh / 2}" r="4" fill="{TEXT if left else BG}" '
                       f'style="animation-delay:{j * .15:.2f}s"/>' for j in range(3))
        c.add(f'<g class="t{k} smil-only"><rect x="{ix}" y="{y}" width="70" height="{bh}" rx="20" fill="{fill}"/>{dots}</g>')
    c.render()


def card_stack():
    rings = CFG["stack"]
    cys = [190, 440, 690]
    rx, ry, br = 500, 66, 27
    H = 800
    c = Card("03-tech-stack", W, H)
    c.add(c.text(48, 56, "Tech Stack", "B8", 30, TEXT) + c.text(48, 82, "36 tools across three orbits", "FM", 13, MUTED))
    c.defs.append('<radialGradient id="ballg" cx=".36" cy=".3" r=".75"><stop offset="0" stop-color="#FFFFFF"/>'
                  '<stop offset=".45" stop-color="#F1EADF"/><stop offset="1" stop-color="#B7AD9E"/></radialGradient>'
                  '<radialGradient id="shad" cx=".5" cy=".5" r=".5"><stop offset="0" stop-color="#000" stop-opacity=".55"/>'
                  '<stop offset="1" stop-color="#000" stop-opacity="0"/></radialGradient>')
    c.defs.append(f'<symbol id="ball" viewBox="-32 -32 64 64" overflow="visible"><ellipse cx="3" cy="{br + 3}" rx="{br * .9:.0f}" ry="6" fill="url(#shad)"/>'
                  f'<circle r="{br}" fill="url(#ballg)"/><circle r="{br - 1}" fill="none" stroke="#8E8475" stroke-opacity=".55" stroke-width="2"/>'
                  f'<ellipse cx="-9" cy="-13" rx="9" ry="5" fill="#fff" opacity=".85" transform="rotate(-30 -9 -13)"/></symbol>')
    cx = W / 2
    STEPS = 48
    back, front = [], []
    for ri, ring in enumerate(rings):
        cy = cys[ri]
        c.defs.append(f'<clipPath id="bk{ri}"><rect x="0" y="{cy - 200}" width="{W}" height="200"/></clipPath>'
                      f'<clipPath id="fr{ri}"><rect x="0" y="{cy}" width="{W}" height="200"/></clipPath>')
        tc = ring["color"]
        title = ring["title"]
        c.add(c.text(cx, cy - ry - 52, title, "FM", 13, tc, "middle"))
        lw = tw(title, "FM", 13)
        c.add(f'<line x1="{cx - lw / 2 - 40}" y1="{cy - ry - 56}" x2="{cx - lw / 2 - 12}" y2="{cy - ry - 56}" stroke="{tc}" stroke-opacity=".5"/>'
              f'<line x1="{cx + lw / 2 + 12}" y1="{cy - ry - 56}" x2="{cx + lw / 2 + 40}" y2="{cy - ry - 56}" stroke="{tc}" stroke-opacity=".5"/>')
        dur = [40, 46, 52][ri]
        direction = 1 if ri % 2 == 0 else -1
        items = ring["items"]
        n = len(items)
        bl, fl = [], []
        for k, (slug, label, hx) in enumerate(items):
            tr, sc, op = [], [], []
            for s in range(STEPS + 1):
                th = 2 * math.pi * (k / n + direction * s / STEPS)
                x, y = cx + rx * math.cos(th), cy + ry * math.sin(th)
                depth = (math.sin(th) + 1) / 2
                tr.append(f"{x:.1f} {y:.1f}")
                sc.append(f"{.62 + .43 * depth:.3f}")
                op.append(f"{.45 + .55 * depth:.2f}")
            g = (f'<g transform="translate({tr[0]})" opacity="{op[0]}"><animateTransform attributeName="transform" type="translate" values="{";".join(tr)}" dur="{dur}s" repeatCount="indefinite"/>'
                 f'<animate attributeName="opacity" values="{";".join(op)}" dur="{dur}s" repeatCount="indefinite"/>'
                 f'<g transform="scale({sc[0]})"><animateTransform attributeName="transform" type="scale" values="{";".join(sc)}" dur="{dur}s" repeatCount="indefinite"/>'
                 f'<use href="#ball" x="-32" y="-32" width="64" height="64"/>{c.use_icon(slug, -14, -14, 28, on_cream(hx), label)}</g></g>')
            bl.append(g)
            fl.append(g)
        back.append(f'<g clip-path="url(#bk{ri})">{"".join(bl)}</g>')
        front.append(f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="none" stroke="{tc}" stroke-opacity=".35" stroke-width="2"/>'
                     f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="none" stroke="{tc}" stroke-width="2" stroke-dasharray="2 14" opacity=".8"/>'
                     f'<g clip-path="url(#fr{ri})">{"".join(fl)}</g>')
    for b, f in zip(back, front):
        c.add(b + f)
    c.render()


def card_stats(D):
    c = Card("04-stats", HALF, 420, sample=D["sample"])
    c.add(c.text(32, 50, "GitHub Stats", "B8", 26, TEXT))
    met = [("commits", D["commits"]), ("PRs", D["prs"]), ("issues", D["issues"]),
           ("stars", D["stars"]), ("repos", D["repos"]), ("contrib.", D["contributed"])]
    mx = max(v for _, v in met) or 1
    floor, bw, dx, dy = 340, 32, 14, -9
    c.css += [".grow{animation:grow 1.2s cubic-bezier(.2,.8,.2,1) both}", kf("grow", [(0, "transform:scaleY(0)"), (100, "transform:scaleY(1)")]),
              ".pop{animation:pop .5s cubic-bezier(.3,1.6,.5,1) both}", kf("pop", [(0, "transform:scale(0);opacity:0"), (100, "transform:none;opacity:1")]),
              ".flip{animation:flip 6s ease-in-out infinite}",
              kf("flip", [(0, "transform:scaleX(1)"), (78, "transform:scaleX(1)"), (86, "transform:scaleX(0)"), (94, "transform:scaleX(1)"), (100, "transform:scaleX(1)")])]
    c.add(f'<path d="M28 {floor} L{28 + dx * 2} {floor + dy * 2} L420 {floor + dy * 2} L406 {floor}Z" fill="#17191C"/>')
    for i, (lbl, v) in enumerate(met):
        x = 46 + i * 60
        h = 24 + 190 * math.log1p(v) / math.log1p(mx)
        col = ACCENTS[i % 4]
        top = floor - h
        bar = (f'<rect x="{x}" y="{top:.1f}" width="{bw}" height="{h:.1f}" fill="{col}"/>'
               f'<path d="M{x + bw} {top:.1f} l{dx} {dy} v{h:.1f} l{-dx} {-dy}z" fill="{mix(col, "#000", .35)}"/>'
               f'<path d="M{x} {top:.1f} l{dx} {dy} h{bw} l{-dx} {-dy}z" fill="{mix(col, "#fff", .3)}"/>')
        c.add(f'<g class="grow fbb" style="animation-delay:{i * .12:.2f}s">{bar}</g>')
        c.add(f'<g class="pop fb" style="animation-delay:{1 + i * .12:.2f}s">{c.text(x + bw / 2 + dx / 2, top + dy - 10, fmt(v), "B7", 15, TEXT, "middle")}</g>')
        c.add(c.text(x + bw / 2, floor + 24, lbl, "FM", 11, MUTED, "middle"))
    score = D["commits"] + 3 * D["prs"] + D["issues"] + 4 * D["stars"] + 2 * D["followers"] + D["repos"]
    rank = next(r for t, r in [(3000, "S"), (1500, "A+"), (700, "A"), (350, "A-"), (150, "B+"), (0, "B")] if score >= t)
    ccx, ccy = 528, 200
    c.defs.append('<radialGradient id="gold" cx=".38" cy=".32" r=".8"><stop offset="0" stop-color="#FFF2B0"/>'
                  '<stop offset=".45" stop-color="#FFD45C"/><stop offset="1" stop-color="#B9822A"/></radialGradient>')
    coin = (f'<ellipse cx="{ccx + 5}" cy="{ccy + 4}" rx="62" ry="62" fill="#8A5A1C"/>'
            f'<circle cx="{ccx}" cy="{ccy}" r="62" fill="url(#gold)"/><circle cx="{ccx}" cy="{ccy}" r="50" fill="none" stroke="#9A6A22" stroke-width="2" stroke-dasharray="3 4"/>'
            + c.text(ccx + 1.5, ccy + 17.5, rank, "B8", 46, "#FFF2B0", "middle") + c.text(ccx, ccy + 16, rank, "B8", 46, "#6B4310", "middle"))
    c.add(f'<g class="flip fb">{coin}</g>')
    c.add(c.text(ccx, ccy + 96, "RANK", "FM", 12, MUTED, "middle"))
    c.sample_tag(HALF - 24, 44)
    c.render()


def card_langs(D):
    c = Card("05-languages", HALF, 420, sample=D["sample"])
    c.add(c.text(32, 50, "Most Used Languages", "B8", 26, TEXT))
    langs = D["langs"][:5]
    other = 100 - sum(p for _, p, _ in langs)
    if other > .5:
        langs.append(("Other", other, "#5A5650"))
    cx, cy, rx, ry, ir, dep = 168, 236, 128, 74, .56, 24
    c.css += [".drop{animation:drop .8s cubic-bezier(.3,1.4,.5,1) both}", kf("drop", [(0, "transform:translateY(-60px);opacity:0"), (100, "transform:none;opacity:1")]),
              ".lift{animation:lift 3.2s ease-in-out infinite}", kf("lift", [(0, "transform:translateY(0)"), (50, "transform:translateY(-10px)"), (100, "transform:translateY(0)")])]

    def P(a, k=1.0, dyy=0):
        return cx + rx * k * math.cos(a), cy + ry * k * math.sin(a) + dyy

    a = -math.pi / 2
    tot = sum(p for _, p, _ in langs)
    slices = []
    for i, (name, pct, col) in enumerate(langs):
        a1 = a + 2 * math.pi * pct / tot
        large = 1 if a1 - a > math.pi else 0
        o0, o1, i0, i1 = P(a), P(a1), P(a1, ir), P(a, ir)
        top = (f'M{o0[0]:.1f} {o0[1]:.1f} A{rx} {ry} 0 {large} 1 {o1[0]:.1f} {o1[1]:.1f} L{i0[0]:.1f} {i0[1]:.1f} '
               f'A{rx * ir:.1f} {ry * ir:.1f} 0 {large} 0 {i1[0]:.1f} {i1[1]:.1f}Z')
        walls = ""
        for s0, s1 in [(0, math.pi), (2 * math.pi, 3 * math.pi)]:  # front half (y>cy)
            w0, w1 = max(a, s0), min(a1, s1)
            if w1 > w0:
                p0, p1 = P(w0), P(w1)
                walls += (f'<path d="M{p0[0]:.1f} {p0[1]:.1f} A{rx} {ry} 0 0 1 {p1[0]:.1f} {p1[1]:.1f} v{dep} '
                          f'A{rx} {ry} 0 0 0 {p0[0]:.1f} {p0[1] + dep:.1f}Z" fill="{mix(col, "#000", .38)}"/>')
        inner = ""
        for s0, s1 in [(math.pi, 2 * math.pi), (-math.pi, 0)]:  # inner back wall visible through hole
            w0, w1 = max(a, s0), min(a1, s1)
            if w1 > w0:
                p0, p1 = P(w0, ir), P(w1, ir)
                inner += (f'<path d="M{p0[0]:.1f} {p0[1]:.1f} A{rx * ir:.1f} {ry * ir:.1f} 0 0 1 {p1[0]:.1f} {p1[1]:.1f} v{dep} '
                          f'A{rx * ir:.1f} {ry * ir:.1f} 0 0 0 {p0[0]:.1f} {p0[1] + dep:.1f}Z" fill="{mix(col, "#000", .55)}"/>')
        g = inner + walls + f'<path d="{top}" fill="{col}" stroke="{BG}" stroke-width="1.5"/>'
        g = f'<g class="lift">{g}</g>' if i == 0 else g
        slices.append(f'<g class="drop" style="animation-delay:{i * .18:.2f}s">{g}</g>')
        a = a1
    c.add(f'<ellipse cx="{cx}" cy="{cy + dep + 16}" rx="{rx + 8}" ry="{ry * .5:.0f}" fill="#000" opacity=".35"/>')
    c.add("".join(slices))
    lx, ly = 340, 130
    for i, (name, pct, col) in enumerate(langs):
        y = ly + i * 40
        c.add(f'<g class="drop" style="animation-delay:{.4 + i * .1:.2f}s"><rect x="{lx}" y="{y - 12}" width="14" height="14" rx="4" fill="{col}"/>'
              + c.text(lx + 24, y, name if tw(name, "B5", 15) < 160 else name.split()[0], "B5", 15, TEXT)
              + c.text(HALF - 34, y, f"{pct:.1f}%", "FM", 13, MUTED, "end")
              + f'<rect x="{lx + 24}" y="{y + 8}" width="{(HALF - 34 - lx - 24) * pct / 100:.1f}" height="3" rx="1.5" fill="{col}" opacity=".7"/></g>')
    c.sample_tag(HALF - 24, 44)
    c.render()


def card_streak(D):
    c = Card("06-streak", W, 260, sample=D["sample"])
    total = sum(n for _, n in D["days"])
    first = D["days"][0][0]
    cur, lng = streaks(D["days"])
    c.css += [".fl{animation:fl 1.1s ease-in-out infinite alternate}",
              kf("fl", [(0, "transform:scale(1,1) skewX(0)"), (50, "transform:scale(.94,1.06) skewX(3deg)"), (100, "transform:scale(1.04,.96) skewX(-3deg)")]),
              ".ring{animation:ring 1.8s cubic-bezier(.2,.8,.2,1) both}", kf("ring", [(0, "stroke-dashoffset:390")]),
              ".rise{animation:rise .9s ease-out both}", kf("rise", [(0, "transform:translateY(14px);opacity:0"), (100, "transform:none;opacity:1")])]
    cols = [W / 6, W / 2, 5 * W / 6]
    for x in (W / 3, 2 * W / 3):
        c.add(f'<line x1="{x}" y1="44" x2="{x}" y2="216" stroke="{BORDER}"/>')
    # total
    c.add(f'<g class="rise">{c.text(cols[0], 120, fmt(total), "B8", 50, BUTTER, "middle")}'
          f'{c.text(cols[0], 166, "Total Contributions", "B7", 17, TEXT, "middle")}'
          f'{c.text(cols[0], 194, dfmt(first) + " – Present", "FM", 12, MUTED, "middle")}</g>')
    # current
    rcx, rcy, rr = cols[1], 104, 62
    circ = 2 * math.pi * rr
    prog = min(1, cur[0] / max(1, lng[0]))
    c.add(f'<circle cx="{rcx}" cy="{rcy}" r="{rr}" fill="none" stroke="{BORDER}" stroke-width="7"/>'
          f'<circle class="ring" cx="{rcx}" cy="{rcy}" r="{rr}" fill="none" stroke="{TANG}" stroke-width="7" stroke-linecap="round" '
          f'stroke-dasharray="{circ * prog:.1f} {circ:.1f}" transform="rotate(-90 {rcx} {rcy})"/>')
    fx, fy = rcx, rcy - rr
    c.add(f'<circle cx="{fx}" cy="{fy}" r="17" fill="{BG}"/><g class="fl fbb">'
          f'<path d="M{fx} {fy - 15} C{fx + 9} {fy - 5} {fx + 12} {fy + 2} {fx + 8} {fy + 9} C{fx + 5} {fy + 14} {fx - 5} {fy + 14} {fx - 8} {fy + 9} '
          f'C{fx - 12} {fy + 2} {fx - 6} {fy - 3} {fx - 3} {fy - 8} C{fx - 2} {fy - 3} {fx} {fy - 2} {fx} {fy - 15}Z" fill="{TANG}"/>'
          f'<path d="M{fx} {fy - 2} C{fx + 5} {fy + 3} {fx + 5} {fy + 9} {fx} {fy + 11} C{fx - 5} {fy + 9} {fx - 5} {fy + 4} {fx} {fy - 2}Z" fill="{BUTTER}"/></g>')
    c.add(f'<g class="rise">{c.text(rcx, rcy + 16, str(cur[0]), "B8", 46, TEXT, "middle")}'
          f'{c.text(rcx, 196, "Current Streak", "B7", 17, TANG, "middle")}'
          f'{c.text(rcx, 222, (dfmt(cur[1], False) + " – " + dfmt(cur[2], False)) if cur[0] else "start one today", "FM", 12, MUTED, "middle")}</g>')
    c.add(f'<g class="rise" style="animation-delay:.2s">{c.text(cols[2], 120, str(lng[0]), "B8", 50, SAGE, "middle")}'
          f'{c.text(cols[2], 166, "Longest Streak", "B7", 17, TEXT, "middle")}'
          f'{c.text(cols[2], 194, (dfmt(lng[1], False) + " – " + dfmt(lng[2])) if lng[0] else "—", "FM", 12, MUTED, "middle")}</g>')
    c.sample_tag(W - 24, 36)
    c.render()


def card_tetris(D):
    c = Card("07-contribution-tetris", W, 360, sample=D["sample"])
    dm = dict(D["days"])
    start = D["cal_start"]
    today = dt.date.today()
    cell, pitch = 16, 20
    x0, y0 = 120, 118
    T = 16
    cells = []
    mx = max([dm.get(start + dt.timedelta(days=i), 0) for i in range(371)] + [1])
    busiest = max(((start + dt.timedelta(days=i), dm.get(start + dt.timedelta(days=i), 0)) for i in range(371)
                   if start + dt.timedelta(days=i) <= today), key=lambda t: t[1])
    total = sum(dm.get(start + dt.timedelta(days=i), 0) for i in range(371) if start + dt.timedelta(days=i) <= today)
    c.add(c.text(40, 48, "Contribution Tetris", "B8", 26, TEXT) + c.text(40, 72, f"{fmt(total)} contributions in the last year", "FM", 13, MUTED))
    c.css += [f".cl{{animation:cl {T}s infinite both}}",
              kf("cl", [(0, "transform:translateY(-40px);opacity:0;animation-timing-function:cubic-bezier(.55,0,1,.45)"), (1, "opacity:1"),
                        (4, "transform:translateY(0);animation-timing-function:ease-out"), (5, "transform:translateY(-6px);animation-timing-function:ease-in"),
                        (6, "transform:translateY(0)"), (74, "transform:scale(1);opacity:1"), (78, "transform:scale(1.5);opacity:0"), (100, "transform:scale(1.5);opacity:0")]),
              f".trol{{animation:trol {T}s linear infinite}}",
              kf("trol", [(0, "transform:translateX(0)"), (33.1, f"transform:translateX({52 * pitch}px)"), (70, f"transform:translateX({52 * pitch}px)"),
                          (80, "transform:translateX(0)"), (100, "transform:translateX(0)")]),
              f".held{{animation:held {T}s linear infinite}}", kf("held", [(0, "opacity:1"), (33, "opacity:1"), (34, "opacity:0"), (99, "opacity:0"), (100, "opacity:1")]),
              f".sweep{{animation:sweep {T}s linear infinite}}",
              kf("sweep", [(0, "transform:translateX(-200px)"), (40, "transform:translateX(-200px)"), (60, "transform:translateX(1300px)"), (100, "transform:translateX(1300px)")]),
              f".tip{{animation:tip {T}s ease infinite}}", kf("tip", [(0, "opacity:0"), (38, "opacity:0"), (42, "opacity:1"), (70, "opacity:1"), (73, "opacity:0"), (100, "opacity:0")]),
              ".pulse{animation:pulse 1.6s ease-out infinite}", kf("pulse", [(0, "transform:scale(1);opacity:.9"), (100, "transform:scale(1.9);opacity:0")])]
    mask = []
    months = []
    tipcell = None
    todaycell = None
    for w in range(53):
        col = []
        for d in range(7):
            day = start + dt.timedelta(days=w * 7 + d)
            if day > today:
                continue
            n = dm.get(day, 0)
            x, y = x0 + w * pitch, y0 + d * pitch
            col.append(f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="4" fill="{heat(n, mx)}"/>')
            mask.append(f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="4" fill="#fff"/>')
            if day == busiest[0]:
                tipcell = (x, y)
            if day == today:
                todaycell = (x, y)
            if day.day == 1 or (w == 0 and d == 0):
                months.append((x, day.strftime("%b")))
        cells.append(f'<g class="cl fb" style="animation-delay:{w * .1:.1f}s">{"".join(col)}</g>')
    # crane rail + trolley
    ry = 92
    c.add(f'<line x1="{x0 - 16}" y1="{ry}" x2="{x0 + 53 * pitch}" y2="{ry}" stroke="#3A3E45" stroke-width="4" stroke-linecap="round"/>')
    for k in range(0, 54, 6):
        c.add(f'<line x1="{x0 - 2 + k * pitch}" y1="{ry}" x2="{x0 - 2 + k * pitch}" y2="{ry - 8}" stroke="#3A3E45" stroke-width="2"/>')
    tx = x0 + cell / 2
    c.add(f'<g class="trol"><rect x="{tx - 17}" y="{ry - 12}" width="34" height="13" rx="3" fill="{BUTTER}"/>'
          f'<circle cx="{tx - 9}" cy="{ry + 2}" r="3" fill="#7A6320"/><circle cx="{tx + 9}" cy="{ry + 2}" r="3" fill="#7A6320"/>'
          f'<line x1="{tx}" y1="{ry + 1}" x2="{tx}" y2="{ry + 9}" stroke="{MUTED}" stroke-width="1.5"/>'
          f'<path d="M{tx - 7} {ry + 9} h14 M{tx - 7} {ry + 9} v5 l2 2 M{tx + 7} {ry + 9} v5 l-2 2" stroke="{BUTTER}" stroke-width="2" fill="none"/>'
          f'<rect class="held" x="{tx - 6}" y="{ry + 11}" width="12" height="12" rx="3" fill="{TANG}"/></g>')
    c.add("".join(cells))
    c.defs.append(f'<mask id="gm">{"".join(mask)}</mask><linearGradient id="sw" x1="0" x2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/>'
                  '<stop offset=".5" stop-color="#fff" stop-opacity=".55"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>')
    c.add(f'<g mask="url(#gm)"><rect class="sweep" x="0" y="{y0}" width="140" height="{7 * pitch}" fill="url(#sw)"/></g>')
    if todaycell:
        x, y = todaycell
        c.add(f'<rect class="pulse fb" x="{x}" y="{y}" width="{cell}" height="{cell}" rx="4" fill="none" stroke="{TEXT}" stroke-width="2"/>')
    if tipcell and busiest[1]:
        x, y = tipcell
        t = f"{busiest[1]} on {dfmt(busiest[0], False)}"
        tw_ = tw(t, "FM", 12) + 20
        bx = min(max(x + cell / 2 - tw_ / 2, 20), W - 20 - tw_)
        by = y - 34
        c.add(f'<g class="tip smil-only"><rect x="{bx:.1f}" y="{by}" width="{tw_:.1f}" height="24" rx="6" fill="{TEXT}"/>'
              f'<path d="M{x + cell / 2 - 5} {by + 24} l5 6 l5 -6z" fill="{TEXT}"/>{c.text(bx + 10, by + 16, t, "FM", 12, BG)}</g>')
    for lbl, d in (("Mon", 1), ("Wed", 3), ("Fri", 5)):
        c.add(c.text(x0 - 12, y0 + d * pitch + 12, lbl, "FM", 11, MUTED, "end"))
    last = -99
    for x, m in months:
        if x - last > 34:
            c.add(c.text(x, y0 + 7 * pitch + 18, m, "FM", 11, MUTED))
            last = x
    lx = x0 + 53 * pitch - 5 * 20 - 46
    ly = 326
    c.add(c.text(lx - 10, ly + 12, "Less", "FM", 11, MUTED, "end"))
    for k in range(6):
        c.add(f'<rect x="{lx + k * 20}" y="{ly}" width="15" height="15" rx="4" fill="{HEAT[k]}"/>')
    c.add(c.text(lx + 6 * 20 + 4, ly + 12, "More", "FM", 11, MUTED))
    c.sample_tag(W - 24, 44)
    c.render()


def card_activity(D):
    c = Card("08-activity", W, 400, sample=D["sample"])
    dm = dict(D["days"])
    today = dt.date.today()
    days = [today - dt.timedelta(days=59 - i) for i in range(60)]
    vals = [dm.get(d, 0) for d in days]
    mx = max(vals) or 1
    c.add(c.text(40, 48, "Contribution Activity", "B8", 26, TEXT) + c.text(40, 72, "last 60 days", "FM", 13, MUTED))
    x0, x1, floor, H = 80, 1150, 330, 190
    ddx, ddy = 34, -22
    step = (x1 - x0) / 59
    pts = [(x0 + i * step, floor - 4 - H * v / mx) for i, v in enumerate(vals)]
    # floor grid
    g = []
    for k in range(5):
        ox, oy = ddx * 2 * k / 4, ddy * 2 * k / 4
        g.append(f'<line x1="{x0 + ox:.1f}" y1="{floor + oy:.1f}" x2="{x1 + ox:.1f}" y2="{floor + oy:.1f}" stroke="{BORDER}"/>')
    for i in range(0, 60, 5):
        x = x0 + i * step
        g.append(f'<line x1="{x:.1f}" y1="{floor}" x2="{x + ddx * 2:.1f}" y2="{floor + ddy * 2}" stroke="{BORDER}"/>')
    c.add("".join(g))
    c.defs.append(f'<linearGradient id="ff" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{TANG}"/>'
                  f'<stop offset=".6" stop-color="#8A3F17"/><stop offset="1" stop-color="#2A160C"/></linearGradient>')
    roofs = []
    for i in range(59):
        (ax, ay), (bx, by) = pts[i], pts[i + 1]
        t = ((floor - ay) + (floor - by)) / (2 * H)
        roofs.append(f'<path d="M{ax:.1f} {ay:.1f} L{bx:.1f} {by:.1f} L{bx + ddx:.1f} {by + ddy:.1f} L{ax + ddx:.1f} {ay + ddy:.1f}Z" '
                     f'fill="{mix(BUTTER, TANG, min(1, t))}" stroke="{mix(BUTTER, TANG, min(1, t))}" stroke-width=".6"/>')
    lx_, ly_ = pts[-1]
    cap = f'<path d="M{lx_:.1f} {floor} L{lx_:.1f} {ly_:.1f} L{lx_ + ddx:.1f} {ly_ + ddy:.1f} L{lx_ + ddx:.1f} {floor + ddy}Z" fill="#6B3314"/>'
    front = "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in pts) + f" L{x1:.1f} {floor} L{x0:.1f} {floor}Z"
    c.css += [".up{animation:up 1.8s cubic-bezier(.2,.8,.2,1) both}", kf("up", [(0, "transform:scaleY(0)"), (100, "transform:scaleY(1)")]),
              ".tag{animation:tag .6s 1.6s cubic-bezier(.3,1.6,.5,1) both}", kf("tag", [(0, "transform:scale(0);opacity:0"), (100, "transform:none;opacity:1")])]
    c.add(f'<g class="up fbb">{cap}{"".join(roofs)}<path d="{front}" fill="url(#ff)"/></g>')
    ridge = "M" + " L".join(f"{x + ddx / 2:.1f} {y + ddy / 2:.1f}" for x, y in pts)
    c.add(f'<g class="smil-only"><circle r="7" fill="{TEXT}" stroke="{TANG}" stroke-width="3" opacity="0">'
          f'<set attributeName="opacity" to="1" begin="2s" fill="freeze"/>'
          f'<animateMotion path="{ridge}" dur="9s" begin="2s" repeatCount="indefinite" rotate="0"/></circle></g>')
    pi = max(range(60), key=lambda i: vals[i])
    px, py = pts[pi][0] + ddx / 2, pts[pi][1] + ddy / 2
    t = f"peak · {vals[pi]} on {dfmt(days[pi], False)}"
    tw_ = tw(t, "FM", 12) + 22
    bx = min(max(px - tw_ / 2, 20), W - 20 - tw_)
    c.add(f'<g class="tag fbb"><rect x="{bx:.1f}" y="{py - 42:.1f}" width="{tw_:.1f}" height="26" rx="13" fill="{BUTTER}"/>'
          f'<line x1="{px:.1f}" y1="{py - 16:.1f}" x2="{px:.1f}" y2="{py - 4:.1f}" stroke="{BUTTER}" stroke-width="2"/>'
          f'{c.text(bx + 11, py - 25, t, "FM", 12, BG)}</g>')
    for i in range(0, 60, 10):
        c.add(c.text(x0 + i * step, floor + 26, dfmt(days[i], False), "FM", 11, MUTED, "middle"))
    c.add(c.text(x1, floor + 26, "today", "FM", 11, MUTED, "middle"))
    c.sample_tag(W - 24, 44)
    c.render()


TROPHY_RULES = [("Commits", "commits", [100, 500, 1500]), ("Stars", "stars", [10, 50, 200]), ("Pull Requests", "prs", [5, 25, 100]),
                ("Repositories", "repos", [5, 15, 40]), ("Followers", "followers", [5, 25, 100]), ("Issues", "issues", [5, 20, 60]),
                ("Years", "years", [1, 3, 5])]


def card_trophies(D):
    c = Card("09-trophies", W, 400, sample=D["sample"])
    c.add(c.text(40, 48, "Trophy Cabinet", "B8", 26, TEXT) + c.text(40, 72, "auto-ranked from live stats", "FM", 13, MUTED))
    vals = dict(D, years=max(0, (dt.date.today() - D["created"]).days // 365))
    metals = {3: ("GOLD", ["#7A5212", "#FFE58A", "#C99A2E", "#FFF4C4", "#8E6418"], "S"),
              2: ("SILVER", ["#5C6066", "#F2F4F6", "#A3A8AF", "#FFFFFF", "#6B7077"], "A"),
              1: ("BRONZE", ["#5A2E12", "#F0A66B", "#A8622E", "#FFD1A6", "#6E3A17"], "B"),
              0: ("LOCKED", ["#2A2D33", "#4A4E55", "#33363C", "#55595F", "#2A2D33"], "?")}
    tro = []
    for title, key, th in TROPHY_RULES:
        v = vals[key]
        tier = sum(v >= t for t in th)
        nxt = th[tier] if tier < 3 else th[-1]
        prev = th[tier - 1] if tier else 0
        prog = 1 if tier == 3 else (v - prev) / max(1, nxt - prev)
        tro.append((tier, prog, title, v, nxt))
    tro.sort(key=lambda t: (-t[0], -t[1]))
    for tier, (lbl, stops, _) in metals.items():
        st = "".join(f'<stop offset="{k / (len(stops) - 1):.2f}" stop-color="{s}"/>' for k, s in enumerate(stops))
        c.defs.append(f'<linearGradient id="mt{tier}" x1="0" x2="1" spreadMethod="reflect">{st}'
                      f'<animateTransform attributeName="gradientTransform" type="translate" from="0 0" to="2 0" dur="5s" repeatCount="indefinite"/></linearGradient>')
    c.defs.append('<linearGradient id="spot" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#FFF6E0" stop-opacity=".18"/>'
                  '<stop offset="1" stop-color="#FFF6E0" stop-opacity="0"/></linearGradient>')
    c.css += [".float{animation:float 4s ease-in-out infinite}", kf("float", [(0, "transform:translateY(0)"), (50, "transform:translateY(-7px)"), (100, "transform:translateY(0)")]),
              ".bar{animation:bar 1.4s .4s cubic-bezier(.2,.8,.2,1) both}", kf("bar", [(0, "transform:scaleX(0)"), (100, "transform:scaleX(1)")])]
    sp = W / 7
    for i, (tier, prog, title, v, nxt) in enumerate(tro):
        cx = sp / 2 + i * sp
        base = 262
        name, _, rk = metals[tier]
        fill = f"url(#mt{tier})"
        c.add(f'<path d="M{cx - 8} 84 L{cx + 8} 84 L{cx + 62} 292 L{cx - 62} 292Z" fill="url(#spot)"/>')
        # pedestal
        c.add(f'<path d="M{cx - 54} 276 l12 -10 h96 l-12 10z" fill="#2E3238"/>'
              f'<rect x="{cx - 54}" y="276" width="96" height="34" fill="#1F2226"/><path d="M{cx + 42} 276 l12 -10 v34 l-12 10z" fill="#17191C"/>')
        cup = (f'<path d="M{cx - 30} {base - 22} C{cx - 52} {base - 22} {cx - 52} {base - 58} {cx - 26} {base - 60}" fill="none" stroke="{fill}" stroke-width="6"/>'
               f'<path d="M{cx + 30} {base - 22} C{cx + 52} {base - 22} {cx + 52} {base - 58} {cx + 26} {base - 60}" fill="none" stroke="{fill}" stroke-width="6"/>'
               f'<path d="M{cx - 32} {base - 74} H{cx + 32} Q{cx + 32} {base - 26} {cx} {base - 18} Q{cx - 32} {base - 26} {cx - 32} {base - 74}Z" fill="{fill}"/>'
               f'<ellipse cx="{cx}" cy="{base - 74}" rx="32" ry="6" fill="{stops_dark(tier)}"/>'
               f'<rect x="{cx - 5}" y="{base - 20}" width="10" height="12" fill="{fill}"/>'
               f'<rect x="{cx - 20}" y="{base - 9}" width="40" height="7" rx="2" fill="{fill}"/>'
               + c.text(cx + 1, base - 39, rk, "B8", 22, "#FFFFFF", "middle", 'opacity=".35"')
               + c.text(cx, base - 40, rk, "B8", 22, "#000000", "middle", 'opacity=".45"'))
        c.add(f'<g class="float" style="animation-delay:{i * .35:.2f}s">{cup}</g>')
        c.add(c.text(cx - 6, 297, name, "FM", 10, MUTED, "middle"))
        c.add(c.text(cx, 336, title, "B7", 15, TEXT, "middle"))
        c.add(c.text(cx, 354, f"{fmt(v)}" + ("" if tier == 3 else f" / {fmt(nxt)}"), "FM", 11, MUTED, "middle"))
        col = {3: BUTTER, 2: "#D9DDE2", 1: "#E39A5E", 0: "#4A4E55"}[tier]
        c.add(f'<rect x="{cx - 50}" y="366" width="100" height="5" rx="2.5" fill="{BORDER}"/>'
              f'<rect class="bar fbl" x="{cx - 50}" y="366" width="{100 * max(.03, min(1, prog)):.1f}" height="5" rx="2.5" fill="{col}"/>')
    c.sample_tag(W - 24, 44)
    c.render()


def stops_dark(tier):
    return {3: "#8E6418", 2: "#6B7077", 1: "#6E3A17", 0: "#2A2D33"}[tier]


GLYPHS = {
    "pull shark": lambda x, y: f'<path d="M{x - 14} {y + 8} Q{x - 2} {y - 22} {x + 12} {y - 14} Q{x + 2} {y - 6} {x + 6} {y + 8}Z" fill="{BG}"/><path d="M{x - 18} {y + 13} q6 -5 12 0 t12 0 t12 0" stroke="{BG}" stroke-width="3" fill="none" stroke-linecap="round"/>',
    "yolo": lambda x, y: f'<circle cx="{x}" cy="{y}" r="15" fill="none" stroke="{BG}" stroke-width="3.5"/><path d="M{x - 7} {y} l5 6 l10 -12" stroke="{BG}" stroke-width="4" fill="none" stroke-linecap="round" stroke-linejoin="round"/>',
    "quickdraw": lambda x, y: f'<path d="M{x + 4} {y - 18} L{x - 10} {y + 3} H{x} L{x - 4} {y + 18} L{x + 11} {y - 4} H{x + 1}Z" fill="{BG}"/>',
    "pair extraordinaire": lambda x, y: f'<circle cx="{x - 7}" cy="{y}" r="11" fill="none" stroke="{BG}" stroke-width="3.5"/><circle cx="{x + 7}" cy="{y}" r="11" fill="none" stroke="{BG}" stroke-width="3.5"/>',
    "starstruck": lambda x, y: '<path d="' + "".join(("M" if k == 0 else "L") + f"{x + (17 if k % 2 == 0 else 7) * math.sin(k * math.pi / 5):.1f} {y - (17 if k % 2 == 0 else 7) * math.cos(k * math.pi / 5):.1f} " for k in range(10)) + f'Z" fill="{BG}"/>',
    "galaxy brain": lambda x, y: f'<path d="M{x} {y} m-2 0 a2 2 0 1 1 4 0 a6 6 0 1 1 -12 0 a10 10 0 1 1 20 0 a14 14 0 1 1 -28 0" fill="none" stroke="{BG}" stroke-width="3" stroke-linecap="round"/>',
    "arctic code vault contributor": lambda x, y: "".join(f'<line x1="{x}" y1="{y}" x2="{x + 16 * math.cos(k * math.pi / 3):.1f}" y2="{y + 16 * math.sin(k * math.pi / 3):.1f}" stroke="{BG}" stroke-width="3.5" stroke-linecap="round"/>' for k in range(6)),
    "public sponsor": lambda x, y: f'<path d="M{x} {y + 14} C{x - 22} {y} {x - 14} {y - 18} {x} {y - 7} C{x + 14} {y - 18} {x + 22} {y} {x} {y + 14}Z" fill="{BG}"/>',
}
GLYPHS["heart on your sleeve"] = GLYPHS["public sponsor"]


def card_achievements(ach, sample):
    c = Card("10-achievements", W, 280, sample=sample)
    c.add(c.text(40, 48, "GitHub Achievements", "B8", 26, TEXT))
    ach = ach[:8]
    n = len(ach)
    sp = min(150, (W - 80) / max(1, n))
    x0 = W / 2 - sp * (n - 1) / 2
    c.css += [".spinin{animation:spinin 1s cubic-bezier(.3,1.4,.5,1) both}", kf("spinin", [(0, "transform:rotate(-200deg) scale(0);opacity:0"), (100, "transform:none;opacity:1")]),
              ".hflip{animation:hflip 9s ease-in-out infinite}", kf("hflip", [(0, "transform:scaleX(1)"), (88, "transform:scaleX(1)"), (93, "transform:scaleX(-1)"), (98, "transform:scaleX(1)"), (100, "transform:scaleX(1)")])]
    for i, (name, tier) in enumerate(ach):
        cx, cy, r = x0 + i * sp, 148, 50
        col = ACCENTS[i % 4]
        hexp = " ".join(f"{cx + r * math.cos(math.pi / 6 + k * math.pi / 3):.1f},{cy + r * math.sin(math.pi / 6 + k * math.pi / 3):.1f}" for k in range(6))
        hexi = " ".join(f"{cx + (r - 9) * math.cos(math.pi / 6 + k * math.pi / 3):.1f},{cy + (r - 9) * math.sin(math.pi / 6 + k * math.pi / 3):.1f}" for k in range(6))
        glyph = GLYPHS.get(name.lower(), lambda x, y: f'<circle cx="{x}" cy="{y}" r="12" fill="{BG}"/>')(cx, cy)
        badge = (f'<polygon points="{hexp}" fill="{mix(col, "#000", .35)}" transform="translate(3 4)"/>'
                 f'<polygon points="{hexp}" fill="{col}"/><polygon points="{hexi}" fill="none" stroke="{BG}" stroke-opacity=".25" stroke-width="2"/>{glyph}')
        chip = ""
        if tier > 1:
            chip = (f'<rect x="{cx + 22}" y="{cy - r - 2}" width="34" height="22" rx="11" fill="{TEXT}" stroke="{BG}" stroke-width="3"/>'
                    + c.text(cx + 39, cy - r + 13.5, f"x{tier}", "B8", 13, BG, "middle"))
        c.add(f'<g class="spinin fb" style="animation-delay:{i * .15:.2f}s"><g class="hflip fb" style="animation-delay:{1.5 + i * 1.1:.1f}s">{badge}</g>{chip}</g>')
        lines = wrap(name, "B7", 14, sp - 14)
        for k, ln in enumerate(lines[:2]):
            c.add(c.text(cx, cy + r + 28 + k * 17, ln, "B7", 14, TEXT, "middle"))
    c.sample_tag(W - 24, 44)
    c.render()


def solid_card_css(c):
    c.css += [".float{animation:float 5s ease-in-out infinite}", kf("float", [(0, "transform:translateY(0)"), (50, "transform:translateY(-4px)"), (100, "transform:translateY(0)")]),
              ".shine{animation:shine 7s ease-in-out infinite}", kf("shine", [(0, "transform:translateX(-400px) skewX(-20deg)"), (30, "transform:translateX(1500px) skewX(-20deg)"), (100, "transform:translateX(1500px) skewX(-20deg)")]),
              ".bar{animation:bar 1.4s .3s cubic-bezier(.2,.8,.2,1) both}", kf("bar", [(0, "transform:scaleX(0)"), (100, "transform:scaleX(1)")])]
    c.defs.append('<linearGradient id="sh" x1="0" x2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset=".5" stop-color="#fff" stop-opacity=".45"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>')


def card_leetcode(L):
    w, h = W, 290
    c = Card("11-leetcode", w, h, frame=False, sample=L["sample"])
    solid_card_css(c)
    col, dark = TANG, BG
    c.defs.append(f'<clipPath id="cc"><rect x="6" y="6" width="{w - 12}" height="{h - 16}" rx="18"/></clipPath>')
    inner = [f'<rect x="6" y="6" width="{w - 12}" height="{h - 16}" rx="18" fill="{col}"/>',
             f'<g opacity=".13" transform="rotate(-12 {w - 200} 140)">{c.use_icon("leetcode", w - 380, -40, 320, dark, "LeetCode")}</g>',
             f'<rect class="shine" x="0" y="-40" width="120" height="{h + 80}" fill="url(#sh)"/>']
    inner.append(c.use_icon("leetcode", 44, 40, 40, dark, "LeetCode"))
    inner.append(c.text(96, 72, "LeetCode", "B8", 34, dark))
    inner.append(c.text(46, 108, ("@" + CFG["leetcode"]["username"]) if CFG["leetcode"]["username"] else "competitive programming", "FM", 14, dark, extra='opacity=".75"'))
    inner.append(c.text(44, 200, fmt(L["solved"]), "B8", 86, dark))
    sw = tw(fmt(L["solved"]), "B8", 86)
    inner.append(c.text(52 + sw, 200, f"/ {fmt(L['total'])}", "B7", 26, dark, extra='opacity=".6"'))
    inner.append(c.text(46, 226, "problems solved", "FM", 13, dark, extra='opacity=".75"'))
    bx, bw_ = 560, 380
    for k, (lbl, key, bc) in enumerate([("Easy", "easy", "#1F7A4D"), ("Medium", "medium", "#8A5A00"), ("Hard", "hard", "#A3261E")]):
        y = 70 + k * 56
        a, b = L[key]
        inner.append(c.text(bx, y, lbl, "B7", 18, dark) + c.text(bx + bw_, y, f"{a} / {b}", "FM", 14, dark, "end"))
        inner.append(f'<rect x="{bx}" y="{y + 12}" width="{bw_}" height="10" rx="5" fill="{dark}" opacity=".15"/>'
                     f'<rect class="bar fbl" x="{bx}" y="{y + 12}" width="{max(6, bw_ * a / max(1, b)):.1f}" height="10" rx="5" fill="{bc}"/>')
    kx = 1010
    for k, (lbl, v) in enumerate([("contest rating", L.get("rating") or "—"), ("global rank", fmt(L["ranking"]) if L.get("ranking") else "—")]):
        y = 92 + k * 80
        inner.append(c.text(kx, y, str(v), "B8", 34, dark) + c.text(kx, y + 22, lbl, "FM", 13, dark, extra='opacity=".75"'))
    pr = L["solved"] / max(1, L["total"])
    inner.append(f'<rect x="44" y="246" width="{w - 88}" height="8" rx="4" fill="{dark}" opacity=".15"/>'
                 f'<rect class="bar fbl" x="44" y="246" width="{(w - 88) * pr:.1f}" height="8" rx="4" fill="{dark}"/>')
    c.add(f'<g class="float"><g clip-path="url(#cc)">{"".join(inner)}</g></g>')
    if L["sample"]:
        c.text(0, 0, "sample data", "FM", 11)
        c.add(f'<g class="float"><rect x="{w - 140}" y="22" width="110" height="22" rx="11" fill="none" stroke="{dark}" stroke-dasharray="3 3"/>'
              + c.text(w - 85, 37, "sample data", "FM", 11, dark, "middle") + "</g>")
    c.render()


def card_project(i, p):
    w, h = HALF, 240
    c = Card(f"12-project-{i + 1}", w, h, frame=False)
    solid_card_css(c)
    col, dark = p["color"], BG
    c.defs.append(f'<clipPath id="cc"><rect x="6" y="6" width="{w - 12}" height="{h - 16}" rx="18"/></clipPath>')
    stack_lbl = {s[0]: s[1] for g in CFG["stack"] for s in g["items"]}
    inner = [f'<rect x="6" y="6" width="{w - 12}" height="{h - 16}" rx="18" fill="{col}"/>',
             f'<g opacity=".12" transform="rotate(-12 {w - 90} 110)">{c.use_icon(p["tech"][0], w - 210, 0, 230, dark, stack_lbl.get(p["tech"][0]))}</g>',
             f'<rect class="shine" x="0" y="-40" width="90" height="{h + 80}" fill="url(#sh)"/>']
    # repo book icon
    inner.append(f'<path d="M34 38 h16 a4 4 0 0 1 4 4 v20 h-16 a4 4 0 0 0 -4 4z M34 66 a4 4 0 0 1 4 -4" fill="none" stroke="{dark}" stroke-width="2.2" stroke-linejoin="round"/>')
    ts = fit(p["title"], "B8", 26, w - 200)
    inner.append(c.text(66, 60, p["title"], "B8", ts, dark))
    tx = 66 + tw(p["title"], "B8", ts) + 12
    inner.append(f'<rect x="{tx:.1f}" y="42" width="56" height="22" rx="11" fill="none" stroke="{dark}" stroke-opacity=".6"/>'
                 + c.text(tx + 28, 57, "Public", "FM", 11, dark, "middle"))
    inner.append(c.text(34, 90, f"{USER}/{p['repo']}", "FM", 12, dark, extra='opacity=".7"'))
    for k, ln in enumerate(wrap(p["desc"], "B5", 16, w - 70)[:2]):
        inner.append(c.text(34, 124 + k * 22, ln, "B5", 16, dark))
    ln_, lc = p["lang"]
    inner.append(f'<circle cx="42" cy="{h - 44}" r="6" fill="{lc}" stroke="{dark}" stroke-width="1.5"/>' + c.text(54, h - 39.5, ln_, "FM", 13, dark))
    x = 54 + tw(ln_, "FM", 13) + 22
    for t in p["tech"]:
        lbl = stack_lbl.get(t, t)
        cw = tw(lbl, "FM", 12) + 40
        inner.append(f'<rect x="{x:.1f}" y="{h - 57}" width="{cw:.1f}" height="26" rx="13" fill="{dark}" opacity=".88"/>'
                     + c.use_icon(t, x + 9, h - 51, 14, TEXT, lbl) + c.text(x + 29, h - 39.5, lbl, "FM", 12, TEXT))
        x += cw + 8
    c.add(f'<g class="float" style="animation-delay:{i * .6:.1f}s"><g clip-path="url(#cc)">{"".join(inner)}</g></g>')
    c.render()


def card_button(i, l):
    w, h = 240, 70
    c = Card(f"13-link-{i + 1}", w, h, frame=False)
    c.css += [".glow{animation:glow 2.6s ease-in-out infinite}", kf("glow", [(0, "transform:scaleX(.35);opacity:.5"), (50, "transform:scaleX(1);opacity:1"), (100, "transform:scaleX(.35);opacity:.5")])]
    c.defs.append('<filter id="bl" x="-20%" y="-300%" width="140%" height="700%"><feGaussianBlur stdDeviation="3"/></filter>')
    col = l["hex"]
    c.add(f'<rect x="1" y="1" width="{w - 2}" height="{h - 8}" rx="14" fill="{BG}" stroke="{BORDER}" stroke-width="1.5"/>')
    tw_ = tw(l["label"], "B7", 19)
    gx = (w - (30 + tw_)) / 2
    c.add(c.use_icon(l["icon"], gx, 18, 24, col, l["label"]) + c.text(gx + 34, 37, l["label"], "B7", 19, TEXT))
    st = f'animation-delay:{i * .3:.1f}s'
    c.add(f'<g class="glow fb" style="{st}"><rect x="40" y="{h - 10}" width="{w - 80}" height="4" rx="2" fill="{col}" filter="url(#bl)"/>'
          f'<rect x="40" y="{h - 10}" width="{w - 80}" height="3" rx="1.5" fill="{col}"/></g>')
    c.render()


def card_footer():
    w, h = W, 90
    c = Card("14-footer", w, h, frame=False)
    t = "Thanks for stopping by — let's build something that scales."
    pre = "> "
    fs = 22
    full = tw(pre + t, "FM", fs)
    x0 = (w - full) / 2
    tx = x0 + tw(pre, "FM", fs)
    wd = tw(t, "FM", fs)
    n = len(t)
    c.css += [kf("ft", [(0, f"transform:scaleX(0);animation-timing-function:steps({n},end)"), (45, "transform:scaleX(1)"), (92, "transform:scaleX(1)"), (100, "transform:scaleX(0)")]),
              kf("fc", [(0, f"transform:translateX(0);animation-timing-function:steps({n},end)"), (45, f"transform:translateX({wd:.1f}px)"), (92, f"transform:translateX({wd:.1f}px)"), (100, "transform:translateX(0)")]),
              ".ft{animation:ft 9s linear infinite}", f".fc{{animation:fc 9s linear infinite;transform:translateX({wd:.1f}px)}}",
              ".blink{animation:blink 1s steps(1) infinite}", kf("blink", [(0, "opacity:1"), (50, "opacity:0"), (100, "opacity:1")])]
    c.defs.append(f'<clipPath id="fcp"><rect class="ft fbl" x="{tx:.1f}" y="20" width="{wd + 2:.1f}" height="40"/></clipPath>')
    c.add(c.text(x0, 52, pre, "FM", fs, TANG))
    c.add(f'<g clip-path="url(#fcp)">{c.text(tx, 52, t, "FM", fs, TEXT)}</g>')
    c.add(f'<g class="fc"><rect class="blink" x="{tx + 3:.1f}" y="32" width="12" height="25" fill="{TANG}"/></g>')
    c.render()


def write_readme():
    u = USER
    B = "https://github.com/" + u
    lines = [
        '<div align="center">', "",
        '<img src="profile/cards/01-header.svg" width="100%" alt="Header"/>', "",
        f'<img src="https://komarev.com/ghpvc/?username={u}&color=FF8A3D&style=flat-square&label=profile+views" alt="profile views"/>', "",
        '<img src="profile/cards/02-about.svg" width="100%" alt="About"/>', "",
        '<img src="profile/cards/03-tech-stack.svg" width="100%" alt="Tech stack"/>', "",
        '<img src="profile/cards/04-stats.svg" width="49%" alt="GitHub stats"/> <img src="profile/cards/05-languages.svg" width="49%" alt="Languages"/>', "",
        '<img src="profile/cards/06-streak.svg" width="100%" alt="Streak"/>', "",
        '<img src="profile/cards/07-contribution-tetris.svg" width="100%" alt="Contribution Tetris"/>', "",
        '<img src="profile/cards/08-activity.svg" width="100%" alt="Contribution activity"/>', "",
        '<img src="profile/cards/09-trophies.svg" width="100%" alt="Trophies"/>', "",
        '<img src="profile/cards/10-achievements.svg" width="100%" alt="Achievements"/>', "",
    ]
    lc = CFG["leetcode"]["username"]
    lines += [f'<a href="https://leetcode.com/u/{lc + "/" if lc else ""}"><img src="profile/cards/11-leetcode.svg" width="100%" alt="LeetCode"/></a>', ""]
    pj = [f'<a href="{B}/{p["repo"]}"><img src="profile/cards/12-project-{i + 1}.svg" width="49%" alt="{esc(p["title"])}"/></a>'
          for i, p in enumerate(CFG["projects"])]
    for k in range(0, len(pj), 2):
        lines += [" ".join(pj[k:k + 2]), ""]
    btn_w = "13.4%" if len(CFG["links"]) >= 7 else f"{min(19, 96 // len(CFG['links']))}%"
    lines += [" ".join(f'<a href="{l["url"]}"><img src="profile/cards/13-link-{i + 1}.svg" width="{btn_w}" alt="{l["label"]}"/></a>'
                       for i, l in enumerate(CFG["links"])), "",
              '<img src="profile/cards/14-footer.svg" width="100%" alt="Thanks for stopping by"/>', "", "</div>", ""]
    about = os.path.join(ROOT, "about.md")
    if os.path.exists(about):
        lines += ["<details>", "<summary><b>Plain-text version</b></summary>", "", open(about, encoding="utf-8").read().strip(), "", "</details>", ""]
    open(os.path.join(os.path.dirname(ROOT), "README.md"), "w", encoding="utf-8").write("\n".join(lines))
    log("README.md written")


def main():
    lc_links = {l["icon"]: l for l in CFG["links"]}
    if CFG["leetcode"]["username"] and "leetcode" in lc_links:
        lc_links["leetcode"]["url"] = f"https://leetcode.com/u/{CFG['leetcode']['username']}/"
    slugs = [s[0] for g in CFG["stack"] for s in g["items"]] + CFG["orbit"] + ["leetcode"] + [l["icon"] for l in CFG["links"]]
    slugs += [t for p in CFG["projects"] for t in p["tech"]]
    ensure_icons(slugs)
    D = fetch_data()
    photo = avatar_image(D["avatar"])
    ach, ach_sample = fetch_achievements()
    L = fetch_leetcode()
    card_header(D, photo)
    card_chat(photo)
    card_stack()
    card_stats(D)
    card_langs(D)
    card_streak(D)
    card_tetris(D)
    card_activity(D)
    card_trophies(D)
    card_achievements(ach, ach_sample)
    card_leetcode(L)
    for i, p in enumerate(CFG["projects"]):
        card_project(i, p)
    for i, l in enumerate(CFG["links"]):
        card_button(i, l)
    card_footer()
    write_readme()


if __name__ == "__main__":
    main()
