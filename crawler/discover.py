"""Descubre el portal de empleo (ATS) de cada empresa de data/seed.psv.

Estrategia: abre la web de la empresa, sigue los enlaces de empleo y busca
enlaces a ATS conocidos. Solo acepta lo que la propia web de la empresa enlaza,
para no confundir empresas con nombres parecidos.
Salida: data/companies.json
"""
import json, re, sys, concurrent.futures as cf
from urllib.parse import urljoin, urlparse
import requests

UA = {"User-Agent": "Mozilla/5.0 (compatible; CanteraBot/0.1; +contacto en README)"}
T = 15

ATS_PATTERNS = [
    ("greenhouse", r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board(?:/js)?\?for=)?([a-z0-9_\-]+)"),
    ("lever", r"jobs\.(?:eu\.)?lever\.co/([a-z0-9_\-\.]+)"),
    ("ashby", r"jobs\.ashbyhq\.com/([A-Za-z0-9_\-\.%]+)"),
    ("workable", r"apply\.workable\.com/([a-z0-9_\-]+)"),
    ("workable", r"https?://([a-z0-9_\-]+)\.workable\.com"),
    ("teamtailor", r"https?://([a-z0-9_\-]+)\.teamtailor\.com"),
    ("personio", r"https?://([a-z0-9_\-]+)\.jobs\.personio\.(?:com|de)"),
    ("recruitee", r"https?://([a-z0-9_\-]+)\.recruitee\.com"),
    ("smartrecruiters", r"(?:careers|jobs)\.smartrecruiters\.com/([A-Za-z0-9_\-]+)"),
    ("bamboohr", r"https?://([a-z0-9_\-]+)\.bamboohr\.com"),
    ("breezy", r"https?://([a-z0-9_\-]+)\.breezy\.hr"),
    ("gupy", r"https?://([a-z0-9_\-]+)\.gupy\.io"),
    ("inhire", r"https?://([a-z0-9_\-]+)\.inhire\.app"),
    ("factorial", r"https?://([a-z0-9_\-]+)\.factorialhr\.(?:com|es)"),
    ("join", r"join\.com/companies/([a-z0-9_\-]+)"),
    ("rippling", r"ats\.rippling\.com/(?:[a-z\-]+/)?([a-z0-9_\-]+)/jobs"),
    ("pinpoint", r"https?://([a-z0-9_\-]+)\.pinpointhq\.com"),
    ("getonbrd", r"getonbrd\.com/(?:companies|empresas)/([a-z0-9_\-]+)"),
    ("solides", r"https?://([a-z0-9_\-]+)\.(?:solides\.jobs|vagas\.solides\.com\.br)"),
    ("quickin", r"jobs\.quickin\.io/([a-z0-9_\-]+)"),
    ("workday", r"https?://([a-z0-9_\-]+\.wd\d+\.myworkdayjobs\.com/[A-Za-z0-9_\-/]+)"),
    ("comeet", r"comeet\.com/jobs/([A-Za-z0-9_\-]+/[A-Z0-9\.]+)"),
    ("jobvite", r"jobs\.jobvite\.com/([a-z0-9_\-]+)"),
    ("homerun", r"https?://([a-z0-9_\-]+)\.homerun\.co"),
    ("kenoby", r"jobs\.kenoby\.com/([a-z0-9_\-]+)"),
    ("abler", r"https?://([a-z0-9_\-]+)\.abler\.com\.br"),
    ("pandape", r"https?://([a-z0-9_\-]+)\.pandape\.(?:infojobs\.com\.br|computrabajo\.com)"),
    ("sesame", r"app\.sesametime\.com/jobs/([a-z0-9_\-]+)"),
    ("bizneo", r"https?://([a-z0-9_\-]+)\.bizneohr\.com"),
    ("welcomekit", r"welcometothejungle\.com/[a-z]{2}/companies/([a-z0-9_\-]+)"),
    ("linkedin", r"linkedin\.com/company/([A-Za-z0-9_\-%]+)/jobs"),
]
BAD = {"www", "app", "api", "help", "support", "blog", "embed", "careers", "jobs", "status", "info", "docs", "cdn", "assets", "static", "js", "j", "o", "apply", "en", "es", "pt"}
CAREER_WORDS = re.compile(r"career|jobs?\b|join|hiring|work-with|trabaja|empleo|talento|unete|únete|carreira|vagas|trabalhe|equipo|team|about|nosotros|sobre|company", re.I)
PATHS = ["/careers", "/jobs", "/join-us", "/trabaja-con-nosotros", "/empleo", "/carreiras", "/about", "/careers/", "/en/careers", "/company/careers", "/trabalhe-conosco", "/unete", "/work-with-us"]


def get(url):
    try:
        r = requests.get(url, headers=UA, timeout=T, allow_redirects=True)
        if r.status_code == 200 and "html" in r.headers.get("content-type", "html"):
            return r.url, r.text[:1_500_000]
    except Exception:
        pass
    return None, ""


def scan(html, final_url=""):
    hits = []
    blob = html + " " + final_url
    for ats, pat in ATS_PATTERNS:
        for m in re.finditer(pat, blob, re.I):
            slug = m.group(1).strip("/.")
            if slug.lower() in BAD or len(slug) < 2:
                continue
            hits.append((ats, slug if ats in ("workday", "comeet", "ashby", "smartrecruiters") else slug.lower()))
    return hits


def discover(c):
    dom = c["dominio"]
    seen, hits, pages = set(), [], 0
    reach = False
    queue = [f"https://{dom}", f"https://www.{dom}"]
    for p in PATHS:
        queue.append(f"https://{dom}{p}")
    for sub in ("careers", "jobs", "join", "work"):
        queue.append(f"https://{sub}.{dom}")
    i = 0
    while i < len(queue) and pages < 22:
        u = queue[i]; i += 1
        if u in seen: continue
        seen.add(u)
        final, html = get(u)
        if not html: continue
        pages += 1; reach = True
        h = scan(html, final or "")
        if "teamtailor" in html.lower() and final and not any(a == "teamtailor" for a, _ in h):
            host = urlparse(final).netloc
            if "career" in host or "jobs" in host or "join" in host or "trabaja" in host:
                h.append(("teamtailor_custom", host))
        hits += h
        if i <= 2:  # enlaces de empleo desde la home
            for m in re.finditer(r'href=["\']([^"\'#]+)["\']', html):
                href = m.group(1)
                if CAREER_WORDS.search(href) and not re.search(r"\.(png|jpg|svg|css|js|pdf)(\?|$)", href):
                    full = urljoin(final, href)
                    if urlparse(full).netloc.endswith(dom) or "career" in full or "jobs" in full:
                        if full not in seen and len(queue) < 40:
                            queue.insert(i, full)
        strong = [x for x in hits if x[0] not in ("linkedin", "welcomekit")]
        if strong and pages >= 3: break
    # prioriza ATS rastreables frente a LinkedIn/WTTJ
    order = [a for a, _ in ATS_PATTERNS] + ["teamtailor_custom"]
    best = None
    if hits:
        from collections import Counter
        cnt = Counter(hits)
        cand = sorted(cnt, key=lambda x: (x[0] in ("linkedin", "welcomekit"), -cnt[x]))
        best = cand[0]
    c2 = dict(c); c2["web_ok"] = reach
    c2["ats"], c2["slug"] = (best if best else (None, None))
    c2["candidatos"] = sorted({f"{a}:{s}" for a, s in hits})[:8]
    return c2


def load_seed(path="data/seed.psv"):
    out = []
    for l in open(path, encoding="utf-8"):
        l = l.strip()
        if not l or l.startswith("#"): continue
        p = (l.split("|") + [""] * 6)[:6]
        out.append({"nombre": p[0], "dominio": p[1], "pais": p[2], "sectores": [s for s in p[3].split(",") if s],
                    "inversores": [s for s in p[4].split(";") if s], "modo": p[5] or "todo"})
    return out


if __name__ == "__main__":
    seed = load_seed()
    with cf.ThreadPoolExecutor(32) as ex:
        res = list(ex.map(discover, seed))
    json.dump(res, open("data/companies.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    from collections import Counter
    print(Counter(r["ats"] for r in res).most_common())
    print("web no accesible:", sum(not r["web_ok"] for r in res))
