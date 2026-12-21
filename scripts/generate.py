#!/usr/bin/env python3
"""Build the terminal-style profile card, the link buttons and the README button row.

Reads profile.json. When GITHUB_TOKEN is set (as in GitHub Actions) it also refreshes
the GitHub stats; otherwise it reuses assets/stats.json. Standard library only.
"""
import calendar
import datetime as dt
import json
import math
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
STATS_FILE = ASSETS / "stats.json"

FONT = ("ui-monospace,SFMono-Regular,'Cascadia Mono',Consolas,'DejaVu Sans Mono',"
        "'Liberation Mono',Menlo,monospace")

THEMES = {
    "dark": dict(bg="#161b22", border="#30363d", text="#c9d1d9", key="#ffa657",
                 value="#a5d6ff", dots="#616e7f", add="#3fb950", dele="#f85149",
                 art="#c9d1d9", art_fill="#545d68", btn_bg="#21262d"),
    "light": dict(bg="#f6f8fa", border="#d0d7de", text="#24292f", key="#953800",
                  value="#0a3069", dots="#8c959f", add="#1a7f37", dele="#cf222e",
                  art="#57606a", art_fill="#b1bac4", btn_bg="#ffffff"),
}

# Right column (info) metrics
FS, CW, LH, W = 13.5, 8.1, 19, 58          # font size, cell width, line height, cells per line
# Left column (ASCII art) metrics
AFS, ACW, ALH = 11, 6.6, 13
ART_COLS, ART_ROWS = 48, 32
PAD, GAP = 24, 28
FRAMES, SPIN_SECONDS = 48, 7


# ---------------------------------------------------------------- helpers
def cells(s):
    """Display width in terminal cells (CJK counts as two)."""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def fmt(n):
    return f"{n:,}"


def plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def uptime(since, today):
    y, m, d = today.year - since.year, today.month - since.month, today.day - since.day
    if d < 0:
        m -= 1
        py, pm = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
        d += calendar.monthrange(py, pm)[1]
    if m < 0:
        y -= 1
        m += 12
    return f"{plural(y, 'year')}, {plural(m, 'month')}, {plural(d, 'day')}"


# ---------------------------------------------------------------- GitHub stats
def gh(path):
    req = urllib.request.Request(
        "https://api.github.com" + path,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "profile-card",
                 "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        body = r.read()
        return r.status, (json.loads(body) if body else None)


def fetch_stats(user, old):
    stats = dict(old)
    _, u = gh(f"/users/{user}")
    stats["created_at"] = u["created_at"][:10]
    stats["followers"] = u["followers"]

    repos, page = [], 1
    while True:
        _, batch = gh(f"/users/{user}/repos?type=owner&per_page=100&page={page}")
        repos += batch
        if len(batch) < 100:
            break
        page += 1
    own = [r for r in repos if not r["fork"]]
    stats["repos"] = len(own)
    stats["stars"] = sum(r["stargazers_count"] for r in own)

    try:
        _, s = gh(f"/search/commits?q=author:{user}&per_page=1")
        stats["commits"] = s["total_count"]
    except urllib.error.HTTPError as e:
        print(f"warn: commit search failed ({e.code}), keeping old value", file=sys.stderr)

    # Lines of code you wrote in your own repos (GitHub computes this lazily: 202 = try again)
    loc_cache = old.get("loc_by_repo", {})
    new_cache = {}
    for r in own:
        name, got = r["full_name"], None
        for _ in range(4):
            status, data = gh(f"/repos/{name}/stats/contributors")
            if status == 200 and isinstance(data, list):
                got = [0, 0]
                for c in data:
                    if (c.get("author") or {}).get("login", "").lower() == user.lower():
                        got[0] += sum(w["a"] for w in c["weeks"])
                        got[1] += sum(w["d"] for w in c["weeks"])
                break
            if status == 204:  # empty repository
                got = [0, 0]
                break
            time.sleep(3)
        new_cache[name] = got if got is not None else loc_cache.get(name, [0, 0])
    stats["loc_by_repo"] = new_cache
    stats["loc_add"] = sum(v[0] for v in new_cache.values())
    stats["loc_del"] = sum(v[1] for v in new_cache.values())
    return stats


def load_stats(user):
    old = json.loads(STATS_FILE.read_text()) if STATS_FILE.exists() else {}
    base = dict(repos=0, stars=0, commits=0, followers=0, loc_add=0, loc_del=0)
    base.update(old)
    if os.environ.get("GITHUB_TOKEN"):
        try:
            base = fetch_stats(user, base)
        except Exception as e:  # keep the card building even if the API is down
            print(f"warn: could not refresh stats: {e}", file=sys.stderr)
    return base


# ---------------------------------------------------------------- right column lines
# A line is a list of (text, css class) segments.
def kv(key, value_segs, width, lead=". "):
    vw = sum(cells(t) for t, _ in value_segs)
    dots = max(width - cells(lead) - cells(key) - 2 - 1 - vw, 2)
    return ([(lead, "t"), (key, "k"), (":", "t"), (" " + "." * dots + " ", "d")]
            + value_segs)


def rule(label, cls="k", width=W):
    fill = width - cells(label) - 1
    return [(label, cls), (" " + "─" * fill, "d")]


def info_lines(profile, stats, today):
    since_s = profile.get("uptime_since") or stats.get("created_at") or today.isoformat()
    up = uptime(dt.date.fromisoformat(since_s), today)

    lines = [rule(profile["header"])]
    for i, sec in enumerate(profile["sections"]):
        if i:
            lines.append([(".", "t")])
        if sec.get("title"):
            lines.append([("- ", "t")] + rule(sec["title"], "t", W - 2))
        for key, val in sec["rows"]:
            lines.append(kv(key, [(val.replace("{uptime}", up), "v")], W))

    half_l = (W - 3) // 2
    half_r = W - 3 - half_l

    def pair(k1, v1, k2, v2):
        left = kv(k1, [(fmt(v1), "v")], half_l)
        right = kv(k2, [(fmt(v2), "v")], half_r, lead="")
        return left + [(" | ", "t")] + right

    lines += [[(".", "t")], [("- ", "t")] + rule("GitHub Stats", "t", W - 2),
              pair("Repos", stats["repos"], "Stars", stats["stars"]),
              pair("Commits", stats["commits"], "Followers", stats["followers"]),
              kv("Lines of Code", [
                  (fmt(stats["loc_add"] - stats["loc_del"]), "v"), (" ( ", "t"),
                  (fmt(stats["loc_add"]) + "++", "a"), (", ", "t"),
                  (fmt(stats["loc_del"]) + "--", "x"), (" )", "t")], W),
              [(".", "t")],
              [(">", "k"), (" ", "t"), ("_", "cur")]]
    return lines


def svg_line(x, y, segs):
    n = sum(cells(t) for t, _ in segs)
    inner = "".join(f'<tspan class="{c}">{escape(t)}</tspan>' for t, c in segs)
    return (f'<text x="{x}" y="{y}" textLength="{n * CW:.1f}" lengthAdjust="spacing" '
            f'xml:space="preserve">{inner}</text>')


# ---------------------------------------------------------------- ASCII art
def donut_frame(a, b, cols=ART_COLS, rows=ART_ROWS):
    """One shaded torus rendered as text, rotated by angles a (x axis) and b (z axis)."""
    shades = ".,-~:;=!*#$@"
    r1, r2, k2 = 1.0, 2.0, 5.0
    k1 = cols * k2 * 0.42 / (r1 + r2)
    aspect = ACW / ALH
    out = [[" "] * cols for _ in range(rows)]
    zbuf = [[0.0] * cols for _ in range(rows)]
    ca, sa, cb, sb = math.cos(a), math.sin(a), math.cos(b), math.sin(b)
    for i in range(0, 628, 5):
        th = i / 100
        ct, st = math.cos(th), math.sin(th)
        for j in range(0, 628, 2):
            ph = j / 100
            cp, sp = math.cos(ph), math.sin(ph)
            cx, cy = r2 + r1 * ct, r1 * st
            x = cx * (cb * cp + sa * sb * sp) - cy * ca * sb
            y = cx * (sb * cp - sa * cb * sp) + cy * ca * cb
            z = k2 + ca * cx * sp + cy * sa
            ooz = 1 / z
            xp = int(cols / 2 + k1 * ooz * x)
            yp = int(rows / 2 - k1 * ooz * y * aspect)
            lum = cp * ct * sb - ca * ct * sp - sa * st + cb * (ca * st - ct * sa * sp)
            if 0 <= xp < cols and 0 <= yp < rows and lum > 0 and ooz > zbuf[yp][xp]:
                zbuf[yp][xp] = ooz
                out[yp][xp] = shades[min(int(lum * 8), len(shades) - 1)]
    return ["".join(r).rstrip() for r in out]


def art_frames(profile, theme):
    """Return (frames, font size). "ascii" is "donut" or a text file path, which may
    contain {theme} so dark and light cards can use different shading."""
    src = profile.get("ascii", "donut")
    if src == "donut":
        return [donut_frame(1.0 + 2 * math.pi * f / FRAMES, 2 * math.pi * f / FRAMES)
                for f in range(FRAMES)], AFS
    lines = (ROOT / src.format(theme=theme)).read_text(encoding="utf-8").rstrip("\n").split("\n")
    cols = max(len(l) for l in lines)
    # shrink the font so any art fits the same box as the donut
    fs = min(AFS, ART_COLS * ACW / (cols * ACW / AFS), ART_ROWS * ALH / (len(lines) * ALH / AFS))
    return [lines], fs


def art_fill(profile):
    """Optional second layer ("ascii_fill"), drawn under the art in a paler colour."""
    src = profile.get("ascii_fill")
    if not src or profile.get("ascii", "donut") == "donut":
        return []
    return (ROOT / src).read_text(encoding="utf-8").rstrip("\n").split("\n")


def svg_art(frames, x, y0, lh, fill=()):
    def block(lines):
        return "".join(f'<tspan x="{x}" y="{y0 + i * lh:.1f}">{escape(l)}</tspan>'
                       for i, l in enumerate(lines))

    if len(frames) == 1:
        under = f'<text class="art af" xml:space="preserve">{block(fill)}</text>\n' if fill else ""
        return under + f'<text class="art" xml:space="preserve">{block(frames[0])}</text>'
    n, out = len(frames), []
    for i, fr in enumerate(frames):
        delay = i * SPIN_SECONDS / n - SPIN_SECONDS
        out.append(f'<text class="art f{" f0" if i == 0 else ""}" style="animation-delay:'
                   f'{delay:.3f}s" xml:space="preserve">{block(fr)}</text>')
    return "\n".join(out)


# ---------------------------------------------------------------- card
def card(profile, stats, theme, today):
    c = THEMES[theme]
    lines = info_lines(profile, stats, today)
    frames, afs = art_frames(profile, theme)
    alh = afs * ALH / AFS
    fill = art_fill(profile)
    art_rows = max(len(f) for f in [*frames, fill])
    art_w = ART_COLS * ACW
    width = round(PAD + art_w + GAP + W * CW + PAD)
    height = round(max(len(lines) * LH, ART_ROWS * ALH) + 2 * PAD)
    rx = PAD + art_w + GAP
    ry = round((height - len(lines) * LH) / 2 + FS)
    ay = (height - art_rows * alh) / 2 + afs
    step = 100 / len(frames)
    style = f"""
text{{font-family:{FONT};font-size:{FS}px;fill:{c['text']}}}
.art{{font-size:{afs:.2f}px;fill:{c['art']}}} .af{{fill:{c['art_fill']}}}
.k{{fill:{c['key']}}} .v{{fill:{c['value']}}} .d{{fill:{c['dots']}}}
.a{{fill:{c['add']}}} .x{{fill:{c['dele']}}} .t{{fill:{c['text']}}}
.f{{opacity:0;animation:spin {SPIN_SECONDS}s steps(1,end) infinite}}
@keyframes spin{{0%{{opacity:1}}{step:.4f}%{{opacity:0}}100%{{opacity:0}}}}
.cur{{fill:{c['key']};animation:blink 1.1s steps(1,end) infinite}}
@keyframes blink{{50%{{opacity:0}}}}
@media (prefers-reduced-motion:reduce){{.f,.cur{{animation:none}}.f0{{opacity:1}}}}
"""
    body = "\n".join(svg_line(rx, ry + i * LH, segs) for i, segs in enumerate(lines))
    user = escape(profile["username"])
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title">
<title id="title">{user}'s profile card</title>
<style>{style}</style>
<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="8" fill="{c['bg']}" stroke="{c['border']}"/>
{svg_art(frames, PAD, ay, alh, fill)}
{body}
</svg>
"""


# ---------------------------------------------------------------- buttons
ICONS = {
    "folder": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "star": '<path d="M12 3l2.8 5.9 6.2.7-4.6 4.3 1.3 6.2L12 17l-5.7 3.1 1.3-6.2L3 9.6l6.2-.7z"/>',
    "mail": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 7l9 6 9-6"/>',
    "monitor": '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
    "link": '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/>'
            '<path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
    "code": '<path d="M8 8l-4 4 4 4M16 8l4 4-4 4M13.5 5l-3 14"/>',
}


def button(label, icon, theme):
    c = THEMES[theme]
    w, h = 260, 44
    tw = len(label) * 9.6 + (len(label) - 1) * 2
    gx = (w - (22 + 10 + tw)) / 2
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{escape(label)}">
<rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="6" fill="{c['btn_bg']}" stroke="{c['border']}"/>
<rect x="1" y="{h - 4}" width="{w - 2}" height="3" fill="{c['key']}"/>
<g transform="translate({gx:.1f} 10) scale(0.92)" fill="none" stroke="{c['key']}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{ICONS.get(icon, ICONS['link'])}</g>
<text x="{gx + 32:.1f}" y="27" font-family="{FONT}" font-size="16" letter-spacing="2" fill="{c['text']}">{escape(label)}</text>
</svg>
"""


def readme_buttons(profile):
    parts = []
    for b in profile["buttons"]:
        if not b.get("url"):
            continue
        slug = re.sub(r"[^a-z0-9]+", "-", b["label"].lower()).strip("-")
        parts.append(
            f'<a href="{escape(b["url"])}"><picture>'
            f'<source media="(prefers-color-scheme: dark)" srcset="assets/btn-{slug}-dark.svg">'
            f'<source media="(prefers-color-scheme: light)" srcset="assets/btn-{slug}-light.svg">'
            f'<img alt="{escape(b["label"])}" src="assets/btn-{slug}-dark.svg" width="31%">'
            f'</picture></a>')
    return "\n".join(parts)


def main():
    profile = json.loads((ROOT / "profile.json").read_text(encoding="utf-8"))
    today = dt.date.today()
    stats = load_stats(profile["username"])
    stats["updated"] = today.isoformat()
    ASSETS.mkdir(exist_ok=True)
    STATS_FILE.write_text(json.dumps(stats, indent=2, ensure_ascii=False) + "\n")

    for theme in THEMES:
        (ASSETS / f"card-{theme}.svg").write_text(card(profile, stats, theme, today),
                                                  encoding="utf-8")
        for b in profile["buttons"]:
            slug = re.sub(r"[^a-z0-9]+", "-", b["label"].lower()).strip("-")
            (ASSETS / f"btn-{slug}-{theme}.svg").write_text(
                button(b["label"], b.get("icon", "link"), theme), encoding="utf-8")

    readme = ROOT / "README.md"
    text = readme.read_text(encoding="utf-8")
    text = re.sub(r"(<!-- buttons:start -->).*?(<!-- buttons:end -->)",
                  lambda m: f"{m.group(1)}\n{readme_buttons(profile)}\n{m.group(2)}",
                  text, flags=re.S)
    readme.write_text(text, encoding="utf-8")
    print(f"card built for {profile['username']} (art: {profile.get('ascii', 'donut')})")


if __name__ == "__main__":
    main()
