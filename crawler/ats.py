"""Adaptadores por ATS: cada uno devuelve una lista de vacantes normalizadas.

Solo se usan los endpoints públicos que los propios ATS ofrecen para incrustar
ofertas en webs de empresa (JSON/RSS/XML). No se rastrea LinkedIn ni portales
con muro de acceso.
"""
import html as htmllib
import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import requests

UA = {"User-Agent": "Mozilla/5.0 (compatible; CanteraBot/0.1)"}
T = 25
S = requests.Session()
S.headers.update(UA)


def _get(url, **kw):
    import time
    for i in range(3):
        r = S.get(url, timeout=T, **kw)
        if r.status_code in (429, 500, 502, 503, 403) and i < 2:
            time.sleep(2 + 3 * i)
            continue
        break
    r.raise_for_status()
    return r


def strip(h, n=700):
    if not h:
        return ""
    h = htmllib.unescape(h)
    h = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", h, flags=re.S | re.I)
    h = re.sub(r"<[^>]+>", " ", h)
    h = htmllib.unescape(h)
    h = re.sub(r"\s+", " ", h).strip()
    return h[:n] if n else h


def day(v):
    if not v:
        return ""
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(v / 1000, timezone.utc).strftime("%Y-%m-%d")
    m = re.match(r"(\d{4}-\d{2}-\d{2})", str(v))
    if m:
        return m.group(1)
    for fmt in ("%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z"):
        try:
            return datetime.strptime(str(v), fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return ""


def job(title, url, loc="", dept="", posted="", desc="", remote=None, salary=None, tipo=""):
    return {"titulo": (title or "").strip(), "url": url, "ubicacion": (loc or "").strip(), "depto": (dept or "").strip(),
            "publicado": day(posted), "desc": strip(desc), "desc_full": strip(desc, 6000), "remoto": remote,
            "salario": salary, "tipo": tipo or ""}


# ---------- adaptadores ----------

def greenhouse(slug):
    d = _get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true&pay_transparency=true").json()
    out = []
    for j in d.get("jobs", []):
        sal = None
        for pr in j.get("pay_input_ranges") or []:
            try:
                sal = {"min": int(pr["min_cents"]) / 100, "max": int(pr["max_cents"]) / 100, "moneda": pr.get("currency_type", ""), "periodo": "año"}
                break
            except Exception:
                pass
        out.append(job(j.get("title"), j.get("absolute_url"), (j.get("location") or {}).get("name", ""),
                       ", ".join(x["name"] for x in j.get("departments") or [] if x.get("name")),
                       j.get("first_published") or j.get("updated_at"), j.get("content"), None, sal))
    return out


def lever(slug):
    out = []
    for host in ("api.lever.co", "api.eu.lever.co"):
        try:
            d = _get(f"https://{host}/v0/postings/{slug}?mode=json").json()
        except Exception:
            continue
        if not isinstance(d, list) or not d:
            continue
        for j in d:
            c = j.get("categories") or {}
            sr = j.get("salaryRange") or {}
            sal = {"min": sr.get("min"), "max": sr.get("max"), "moneda": sr.get("currency", ""), "periodo": {"per-year-salary": "año", "per-month-salary": "mes", "per-hour-wage": "hora"}.get(sr.get("interval"), "año")} if sr.get("min") else None
            wt = j.get("workplaceType")
            out.append(job(j.get("text"), j.get("hostedUrl"), c.get("location") or ", ".join(c.get("allLocations") or []), c.get("team") or c.get("department"),
                           j.get("createdAt"), j.get("descriptionPlain") or j.get("description"), True if wt == "remote" else (False if wt else None), sal, c.get("commitment", "")))
        break
    return out


def ashby(slug):
    d = _get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true").json()
    out = []
    for j in d.get("jobs", []):
        if j.get("isListed") is False:
            continue
        sal = None
        comp = j.get("compensation") or {}
        for sc in comp.get("summaryComponents") or []:
            if sc.get("compensationType") == "Salary" and sc.get("minValue"):
                sal = {"min": sc.get("minValue"), "max": sc.get("maxValue"), "moneda": sc.get("currencyCode", ""), "periodo": {"1 YEAR": "año", "1 MONTH": "mes", "1 HOUR": "hora"}.get(sc.get("interval"), "año")}
                break
        loc = j.get("location") or ""
        sec = [x.get("location") for x in j.get("secondaryLocations") or [] if x.get("location")]
        if sec:
            loc = "; ".join([loc] + sec)
        out.append(job(j.get("title"), j.get("jobUrl"), loc, j.get("department") or j.get("team"), j.get("publishedAt"),
                       j.get("descriptionPlain") or j.get("descriptionHtml"), j.get("isRemote"), sal, j.get("employmentType", "")))
    return out


def workable(slug):
    d = _get(f"https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true").json()
    out = []
    for j in d.get("jobs", []):
        loc = ", ".join(x for x in [j.get("city"), j.get("state"), j.get("country")] if x)
        out.append(job(j.get("title"), j.get("url") or j.get("shortlink"), loc, j.get("department"), j.get("published_on") or j.get("created_at"),
                       j.get("description"), j.get("telecommuting"), None, j.get("employment_type", "")))
    return out


def teamtailor(host):
    if "." not in host:
        host = f"{host}.teamtailor.com"
    out, page = [], 0
    ns = {"tt": "https://teamtailor.com/locations"}
    while page < 20:
        r = _get(f"https://{host}/jobs.rss?per_page=100&offset={page * 100}")
        root = ET.fromstring(r.content)
        items = root.findall(".//item")
        for it in items:
            locs = []
            for l in it.findall(".//tt:location", ns):
                city, country = l.findtext("tt:city", "", ns), l.findtext("tt:country", "", ns)
                nm = l.findtext("tt:name", "", ns)
                locs.append(", ".join(x for x in [city or nm, country] if x))
            rs = (it.findtext("remoteStatus") or "").lower()
            out.append(job(it.findtext("title"), it.findtext("link"), "; ".join(dict.fromkeys(locs)), it.findtext("tt:department", "", ns),
                           it.findtext("pubDate"), it.findtext("description"), True if rs == "fully" else (False if rs == "none" else None)))
        if len(items) < 100:
            break
        page += 1
    # el RSS puede repetir páginas si ignora offset
    seen, ded = set(), []
    for j in out:
        if j["url"] not in seen:
            seen.add(j["url"]); ded.append(j)
    return ded


def personio(slug):
    for tld in ("com", "de"):
        try:
            r = _get(f"https://{slug}.jobs.personio.{tld}/xml?language=en")
        except Exception:
            continue
        root = ET.fromstring(r.content)
        out = []
        for p in root.findall("position"):
            offices = [p.findtext("office") or ""] + [o.text or "" for o in p.findall("additionalOffices/office")]
            desc = " ".join((d.findtext("value") or "") for d in p.findall("jobDescriptions/jobDescription"))
            out.append(job(p.findtext("name"), f"https://{slug}.jobs.personio.{tld}/job/{p.findtext('id')}", "; ".join(o for o in offices if o),
                           p.findtext("department") or p.findtext("recruitingCategory"), p.findtext("createdAt"), desc, None, None, p.findtext("schedule") or ""))
        return out
    raise RuntimeError("personio sin feed")


def recruitee(slug):
    d = _get(f"https://{slug}.recruitee.com/api/offers/").json()
    out = []
    for j in d.get("offers", []):
        s = j.get("salary") or {}
        sal = {"min": float(s["min"]), "max": float(s.get("max") or s["min"]), "moneda": s.get("currency", ""), "periodo": {"year": "año", "month": "mes", "hour": "hora"}.get(s.get("period"), "año")} if s.get("min") else None
        out.append(job(j.get("title"), j.get("careers_url"), j.get("location"), j.get("department"), j.get("published_at"), j.get("description"), j.get("remote"), sal))
    return out


def smartrecruiters(slug):
    out, off = [], 0
    while off < 2000:
        d = _get(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100&offset={off}").json()
        for j in d.get("content", []):
            l = j.get("location") or {}
            out.append(job(j.get("name"), f"https://jobs.smartrecruiters.com/{slug}/{j.get('id')}", ", ".join(x for x in [l.get("city"), (l.get("country") or "").upper()] if x),
                           (j.get("department") or {}).get("label", ""), j.get("releasedDate"), "", l.get("remote")))
        off += 100
        if off >= d.get("totalFound", 0):
            break
    return out


def bamboohr(slug):
    d = _get(f"https://{slug}.bamboohr.com/careers/list").json()
    out = []
    for j in d.get("result", []):
        l, a = j.get("location") or {}, j.get("atsLocation") or {}
        loc = ", ".join(x for x in [l.get("city") or a.get("city"), l.get("state") if l.get("state") not in (None, "NA") else None, a.get("country")] if x)
        out.append(job(j.get("jobOpeningName"), f"https://{slug}.bamboohr.com/careers/{j.get('id')}", loc, j.get("departmentLabel"), "", "",
                       True if str(j.get("locationType")) == "1" or (l.get("city") or "").lower() == "remote" else None, None, j.get("employmentStatusLabel") or ""))
    return out


def gupy(slug):
    h = _get(f"https://{slug}.gupy.io/").text
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', h, re.S)
    pp = json.loads(m.group(1))["props"]["pageProps"]
    out = []
    for j in pp.get("jobs") or []:
        a = ((j.get("workplace") or {}).get("address")) or {}
        wt = (j.get("workplace") or {}).get("workplaceType")
        loc = ", ".join(x for x in [a.get("city"), a.get("stateShortName"), a.get("country")] if x)
        out.append(job(j.get("title"), f"https://{slug}.gupy.io/jobs/{j.get('id')}", loc, j.get("department"), "", "", True if wt == "remote" else (False if wt else None)))
    return out


def inhire(slug):
    d = _get("https://api.inhire.app/job-posts/public/pages", headers={"X-Tenant": slug}).json()
    out = []
    for j in d.get("jobsPage") or []:
        wt = (j.get("workplaceType") or "").lower()
        out.append(job(j.get("displayName"), f"https://{slug}.inhire.app/vagas/{j.get('jobId')}", j.get("location"), "", "", "", True if wt == "remote" else (False if wt else None)))
    return out


def factorial(slug):
    r = _get(f"https://{slug}.factorialhr.com/")
    out = []
    for m in re.finditer(r"(<li class='job-offer-item[^>]*>)(.*?)</li>", r.text, re.S):
        tag, body = m.groups()
        at = lambda k: (re.search(k + r"='([^']*)'", tag) or [None, ""])[1]
        url = at("data-job-postings-url")
        if not url:
            continue
        t = re.search(r"font-bold[^>]*>(.*?)</div>", body, re.S)
        title = strip(t.group(1), 160) if t else re.sub(r"-\d+$", "", url.rsplit("/", 1)[-1]).replace("-", " ").capitalize()
        lk = at("data-location-key")
        loc = lk.split(":", 1)[-1].replace("-", " ").title() if lk else ""
        out.append(job(title, url, loc, "", "", "", at("data-is-remote") == "true"))
    return out


def pinpoint(slug):
    d = _get(f"https://{slug}.pinpointhq.com/postings.json").json()
    out = []
    for j in d.get("data", []):
        sal = None
        if j.get("compensation_minimum"):
            sal = {"min": j["compensation_minimum"], "max": j.get("compensation_maximum") or j["compensation_minimum"], "moneda": j.get("compensation_currency", ""), "periodo": {"year": "año", "month": "mes", "hour": "hora"}.get(j.get("compensation_frequency"), "año")}
        wt = j.get("workplace_type")
        out.append(job(j.get("title"), j.get("url"), (j.get("location") or {}).get("name", ""), (j.get("job") or {}).get("department", {}).get("name", "") if isinstance(j.get("job"), dict) else "",
                       "", j.get("description"), True if wt == "remote" else (False if wt else None), sal, j.get("employment_type_text", "")))
    return out


FETCH = {"greenhouse": greenhouse, "lever": lever, "ashby": ashby, "workable": workable, "teamtailor": teamtailor, "teamtailor_custom": teamtailor,
         "personio": personio, "recruitee": recruitee, "smartrecruiters": smartrecruiters, "bamboohr": bamboohr, "gupy": gupy, "inhire": inhire,
         "factorial": factorial, "pinpoint": pinpoint}


# ---------- validación de slugs adivinados ----------

def board_identity(ats, slug):
    """Devuelve (nombre_del_portal, texto_para_evidencia) o None si no existe."""
    try:
        if ats == "greenhouse":
            n = _get(f"https://boards-api.greenhouse.io/v1/boards/{slug}").json().get("name", "")
            t = S.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true", timeout=T).text[:400000]
            return n, t
        if ats == "ashby":
            q = {"operationName": "ApiOrganizationFromHostedJobsPageName", "variables": {"organizationHostedJobsPageName": slug},
                 "query": "query ApiOrganizationFromHostedJobsPageName($organizationHostedJobsPageName: String!) { organization: organizationFromHostedJobsPageName(organizationHostedJobsPageName: $organizationHostedJobsPageName) { name publicWebsite } }"}
            o = S.post("https://jobs.ashbyhq.com/api/non-user-graphql?op=ApiOrganizationFromHostedJobsPageName", json=q, timeout=T).json()["data"]["organization"]
            return (o["name"], o.get("publicWebsite") or "") if o else None
        if ats == "workable":
            r = S.get(f"https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true", timeout=T)
            if r.status_code != 200: return None
            return r.json().get("name", ""), r.text[:400000]
        if ats == "lever":
            for host in ("api.lever.co", "api.eu.lever.co"):
                r = S.get(f"https://{host}/v0/postings/{slug}?mode=json", timeout=T)
                if r.status_code == 200 and r.text.strip().startswith("[{"):
                    return "", r.text[:400000]
            return None
        if ats == "teamtailor":
            r = S.get(f"https://{slug}.teamtailor.com/jobs.rss", timeout=T)
            if r.status_code != 200 or "<rss" not in r.text[:300]: return None
            m = re.search(r"<title>(.*?)</title>", r.text)
            return (htmllib.unescape(m.group(1)) if m else ""), r.text[:400000]
        if ats == "personio":
            r = S.get(f"https://{slug}.jobs.personio.com/xml", timeout=T)
            if r.status_code != 200 or "workzag-jobs" not in r.text[:300]: return None
            m = re.search(r"<subcompany>(.*?)</subcompany>", r.text)
            return (m.group(1) if m else ""), r.text[:400000]
        if ats == "recruitee":
            r = S.get(f"https://{slug}.recruitee.com/api/offers/", timeout=T)
            if r.status_code != 200: return None
            o = r.json().get("offers") or []
            return (o[0].get("company_name", "") if o else ""), r.text[:400000]
        if ats == "smartrecruiters":
            r = S.get(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=5", timeout=T)
            c = r.json().get("content") or []
            if not c: return None
            return (c[0].get("company") or {}).get("name", ""), r.text
        if ats == "gupy":
            r = S.get(f"https://{slug}.gupy.io/", timeout=T)
            m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', r.text, re.S)
            if r.status_code != 200 or not m: return None
            cp = json.loads(m.group(1))["props"]["pageProps"].get("careerPage") or {}
            return cp.get("name", ""), r.text[:400000]
        if ats == "bamboohr":
            r = S.get(f"https://{slug}.bamboohr.com/careers/list", timeout=T)
            if r.status_code != 200 or '"result"' not in r.text[:200]: return None
            return "", r.text
    except Exception:
        return None
    return None
