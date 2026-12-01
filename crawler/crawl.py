"""Rastreo semanal. Lee data/companies.json, descarga las vacantes de cada ATS,
las normaliza y escribe los ficheros que consume la web (site/data/*.json).

Uso:  python crawler/crawl.py
"""
import concurrent.futures as cf
import csv
import hashlib
import json
import os
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import date

sys.path.insert(0, os.path.dirname(__file__))
from ats import FETCH  # noqa: E402

TODAY = date.today().isoformat()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = lambda *a: os.path.join(ROOT, *a)


def na(s):
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()


# ---------- geografía ----------
GEO = [
    ("BR", r"\bbra[sz]il\b|sao paulo|rio de janeiro|belo horizonte|curitiba|florianopolis|recife|porto alegre|campinas|brasilia|salvador|fortaleza|goiania|barueri|osasco|ribeirao|joinville|,\s*(sp|rj|mg|pr|sc|rs|pe|ba|ce|df|go)\b"),
    ("ES", r"\bspain\b|espana|espanha|madrid|barcelona|valencia|sevill|malaga|bilbao|zaragoza|donostia|san sebastian|alicante|murcia|granada|vigo|coruna|pamplona|valladolid|palma|girona|tarragona|castellon|oviedo|gijon|santander|las palmas|tenerife|cadiz|pozuelo|alcobendas|hospitalet|sant cugat|cerdanyola|paterna"),
    ("PT", r"portugal|lisbo|\bporto\b|oporto|coimbra|braga|aveiro|guimaraes"),
    ("MX", r"mexico|cdmx|guadalajara|monterrey|queretaro|puebla|tijuana"),
    ("CO", r"colombia|bogota|medellin|\bcali\b|barranquilla"),
    ("AR", r"argentina|buenos aires|caba\b|rosario|mendoza"),
    ("CL", r"\bchile\b|santiago"),
    ("PE", r"\bperu\b|\blima\b"),
    ("UY", r"uruguay|montevideo"),
    ("EC", r"ecuador|quito|guayaquil"),
    ("CR", r"costa rica|san jose, cr"),
    ("LATAM", r"latam|latin america|latinoamerica|america latina|sola\b"),
    ("US", r"united states|\busa?\b|new york|san francisco|boston|austin|miami|chicago|seattle|los angeles|salt lake|denver|atlanta|washington|texas|california|,\s*(ny|ca|tx|ma|fl|il|wa|ut|co|ga|nc|nj|pa|va|az|oh)\b"),
    ("UK", r"united kingdom|\buk\b|london|manchester|england|edinburgh"),
    ("EU", r"germany|berlin|munich|france|paris|italy|milan|rome|netherlands|amsterdam|poland|warsaw|ireland|dublin|europe|emea|sweden|stockholm|denmark|copenhagen|switzerland|zurich|austria|vienna|belgium|brussels|czech|prague|romania|bucharest|turkey|istanbul|ukraine|greece|athens|hungary|budapest"),
]
GEO = [(k, re.compile(v)) for k, v in GEO]
IBERIA, LATAM = {"ES", "PT"}, {"BR", "MX", "CO", "AR", "CL", "PE", "UY", "EC", "CR", "LATAM"}


def paises(loc):
    t = na(loc)
    found = [k for k, rx in GEO if rx.search(t)]
    if "BR" in found and "PT" in found and not re.search(r"portugal|lisbo|\bporto\b(?! alegre)", t):
        found.remove("PT")
    return found


def region(ps, empresa_pais):
    if not ps:
        ps = [empresa_pais]
        guess = True
    else:
        guess = False
    r = set()
    for p in ps:
        r.add("Iberia" if p in IBERIA else "LATAM" if p in LATAM else "Otros")
    order = ["Iberia", "LATAM", "Otros"]
    return [x for x in order if x in r], ps, guess


# ---------- nivel y familia ----------
LEVELS = [
    ("Dirección", r"\b(chief|c[etfmopr]o|vp|vice president|vicepresident|svp|evp|general manager|managing director|country manager|gerente geral|director general)\b"),
    ("Head / Director", r"\b(head|director|directora|diretor|diretora|gerente|superintendente)\b"),
    ("Principal / Staff", r"\b(principal|staff|distinguished|fellow)\b"),
    ("Lead / Manager", r"\b(lead|leader|manager|team lead|lider|coordinador|coordinadora|coordenador|coordenadora|supervisor|supervisora|responsable|jefe|jefa|encargad[oa])\b"),
    ("Senior", r"\b(senior|sr\.?|s[eê]nior|iii|experienced)\b"),
    ("Prácticas", r"\b(intern|internship|trainee|becari[oa]|practicas|estagio|estagiari[oa]|working student|aprendiz|apprentice)\b"),
    ("Junior", r"\b(junior|jr\.?|graduate|entry|associate|asistente|assistant|auxiliar|ayudante|ayte)\b|\bi$"),
    ("Mid", r"\b(pleno|mid|ii|semi ?senior|ssr)\b"),
]
LEVELS = [(k, re.compile(v)) for k, v in LEVELS]


IC_MANAGER = re.compile(r"\b(product|project|program|account|community|success|marketing|partner|partnerships|brand|content|growth|care|case|office|social media|campaign|delivery|relationship|customer|client|sales|key account|category|deal desk[^,]*|contracts?) (manager|lead)\b")


def nivel(t):
    t = IC_MANAGER.sub(" ", na(t))
    for k, rx in LEVELS:
        if rx.search(t):
            return k
    return "Mid"


FAMS = [
    ("Datos e IA", r"machine learning|\bml\b|\bai\b|\bia\b|data scien|data engineer|data analyst|analytics|deep learning|\bnlp\b|\bllm|computer vision|research scientist|applied scientist|\bdatos\b|\bdados\b|business intelligence|\bbi\b|quantum|cuantic|genai|mlops|inteligencia artificial"),
    ("Clínico y sanitario", r"medic[oa]|doctor|physician|nurse|enfermer|enfermag|vacina|imuniza|coleta|flebotom|biomedic|clinical|clinic[oa]|fisioterap|physio|psicolog|psycholog|therap|terapeuta|farmac|pharmac|auxiliar sociosanitari|cuidador|orthodont|ortodon|higienista|dental|sociosanitari|gerocultor|odontolog|dentist|radiolog|nutri|care (manager|specialist|coordinator)|trabajador[a]? social|atencion domiciliaria|\bsad\b|medical|saude|salud|health coach|tecnico de enfermagem"),
    ("Ciencia e I+D", r"scientist|cientific|research|investigador|laborator|\blab\b|biolog|bioinformat|chemist|quimic|\br&d\b|i\+d|preclinical|regulatory|regulatori|quality assurance|\bqa/ra\b|clinical trial|ensayos|calidad|validation"),
    ("Ingeniería", r"engineer|developer|desarrollador|desenvolvedor|programador|software|backend|frontend|full ?stack|devops|\bsre\b|\bqa\b|mobile|android|\bios\b|security|seguridad|infra|cloud|firmware|hardware|embedded|platform|ingenier|engenheir|tech lead|\bcto\b|sysadmin|it support|soporte tecnico"),
    ("Producto", r"product manager|product owner|\bpm\b|producto|produto|product lead|product ops|head of product|product analyst|product designer"),
    ("Diseño", r"design|disen|\bux\b|\bui\b|creative|creativ"),
    ("Ventas", r"sales|ventas|vendas|account executive|\bae\b|\bsdr\b|\bbdr\b|business development|comercial|partnerships|partner|key account|kam|revenue|closer|pre-?sales|solutions consultant|solution engineer"),
    ("Marketing", r"marketing|growth|content|contenido|seo|brand|comunicacion|communications|social media|\bpr\b|community|performance|demand gen|crm"),
    ("Atención al cliente", r"customer (success|support|care|experience|service)|atencion al cliente|atendimento|soporte|support|\bcx\b|\bcs\b|onboarding|implementation|implantacion|account manager|sucesso do cliente|relacionamento"),
    ("Operaciones", r"operations|operaciones|operacoes|\bops\b|logist|supply|project manager|program manager|proyecto|projeto|strategy|estrategia|chief of staff|expansion|procurement|compras|office|administra|facilit|recepcion|conductor|motorista|frota|mantenimiento|coordinador|coordenador|auxiliar"),
    ("Finanzas y legal", r"finance|financ|accounting|contab|controller|fp&a|treasury|tesorer|legal|lawyer|abogad|advogad|compliance|\btax\b|fiscal|audit|billing|facturacion|faturamento|payroll|nomina|risk|riesgo"),
    ("Personas", r"people|talent|recruit|\bhr\b|rrhh|recursos humanos|human resources|gente|seleccion|learning"),
]
FAMS = [(k, re.compile(v)) for k, v in FAMS]


def familia(title, dept):
    t = na(title)
    for k, rx in FAMS:
        if rx.search(t):
            return k
    d = na(dept)
    for k, rx in FAMS:
        if rx.search(d):
            return k
    return "Otros"


FILTRO_RX = re.compile(r"machine learning|\bml\b|\bai\b|\bia\b|data scien|data engineer|analytics engineer|deep learning|\bnlp\b|\bllm|computer vision|research scientist|applied scientist|quantum|genai|mlops|inteligencia artificial|artificial intelligence|health|salud|saude|clinical|medical")

# ---------- salario en texto libre ----------
CUR = {"€": "EUR", "eur": "EUR", "euros": "EUR", "r$": "BRL", "brl": "BRL", "usd": "USD", "us$": "USD", "$": "USD", "£": "GBP", "gbp": "GBP", "mxn": "MXN", "clp": "CLP", "cop": "COP", "ars": "ARS"}
NUM = r"(\d{1,3}(?:[.,\s]\d{3})+|\d{2,3}\s?k|\d{4,6})"
SAL_RX = re.compile(r"(€|r\$|us\$|\$|£|usd|eur|brl|gbp|mxn)?\s?" + NUM + r"\s?(k)?\s?(€|eur|euros|usd|brl|gbp|mxn)?\s?(?:-|–|—|to|a|y|hasta|até|ate)\s?(€|r\$|us\$|\$|£|usd|eur|brl|gbp|mxn)?\s?" + NUM + r"\s?(k)?\s?(€|eur|euros|usd|brl|gbp|mxn)?", re.I)


def _n(s, k):
    s = s.lower().strip()
    if s.endswith("k"):
        return float(re.sub(r"[^\d]", "", s)) * 1000
    v = float(re.sub(r"[.,\s]", "", s))
    return v * 1000 if (k and v < 1000) else v


def salario_texto(txt):
    for m in SAL_RX.finditer(txt or ""):
        c1, a, k1, c2, c3, b, k2, c4 = m.groups()
        cur = next((x for x in (c1, c2, c3, c4) if x), None)
        if not cur:
            continue
        try:
            lo, hi = _n(a, k1 or k2), _n(b, k2 or k1)
        except ValueError:
            continue
        if not (hi >= lo > 0) or hi > lo * 4:
            continue
        ctx = na(txt[max(0, m.start() - 80): m.end() + 80])
        if not re.search(r"salar|sueldo|compensa|remunera|gross|brut|ote|pay|\bbase\b|retribu|faixa|rango|range|band", ctx):
            continue
        per = "mes" if re.search(r"mes|month|mensal|mensual|/m\b", ctx) else "hora" if re.search(r"hora|hour|/h\b", ctx) else "año"
        if per == "año" and hi < 6000:
            per = "mes"
        if per == "año" and lo < 8000:
            continue
        return {"min": lo, "max": hi, "moneda": CUR.get(cur.lower(), cur.upper()), "periodo": per}
    return None


FX = {"EUR": 1.0, "USD": 0.92, "GBP": 1.17, "BRL": 0.16, "MXN": 0.05, "CLP": 0.00098, "COP": 0.00022, "ARS": 0.0009}  # tipos orientativos, revisar en config


def anual_eur(s):
    if not s or s.get("moneda") not in FX or not s.get("min"):
        return None
    mult = {"año": 1, "mes": 12, "hora": 1800}.get(s.get("periodo"), 1)
    lo, hi = s["min"] * mult * FX[s["moneda"]], (s.get("max") or s["min"]) * mult * FX[s["moneda"]]
    if lo < 3000 or hi > 900000:
        return None
    return [round(lo), round(hi)]


# ---------- rastreo ----------
def crawl_company(c):
    fn = FETCH.get(c.get("ats"))
    if not fn:
        return c, [], "sin portal rastreable"
    try:
        raw = fn(c["slug"])
    except Exception as e:  # noqa: BLE001
        code = getattr(getattr(e, "response", None), "status_code", None)
        if code == 404 or type(e).__name__ == "JSONDecodeError":
            return c, [], "portal inactivo"   # la empresa ha cerrado o movido su portal
        return c, [], f"error: {type(e).__name__} {code or ''}".strip()
    out = []
    for j in raw:
        if not j["titulo"] or not j["url"]:
            continue
        if c.get("modo") == "filtro" and not FILTRO_RX.search(na(j["titulo"] + " " + j["depto"])):
            continue
        ps = paises(j["ubicacion"])
        regs, ps2, geo_inf = region(ps, c["pais"])
        rem = j["remoto"]
        if rem is None and re.search(r"remot|teletrabajo|home office|anywhere", na(j["ubicacion"] + " " + j["titulo"])):
            rem = True
        sal = j["salario"] or salario_texto(j.pop("desc_full", ""))
        j.pop("desc_full", None)
        out.append({
            "id": hashlib.sha1(j["url"].encode()).hexdigest()[:12], "empresa": c["nombre"], "titulo": j["titulo"][:160], "url": j["url"],
            "ubicacion": j["ubicacion"][:120], "paises": ps2, "geo_inferida": geo_inf, "regiones": regs, "remoto": bool(rem),
            "depto": j["depto"][:80], "familia": familia(j["titulo"], j["depto"]), "nivel": nivel(j["titulo"]),
            "publicado": j["publicado"], "salario": sal, "salario_eur": anual_eur(sal), "desc": j["desc"][:420],
            "sectores": c["sectores"],
        })
    return c, out, "ok"


def main():
    comps = json.load(open(P("data", "companies.json"), encoding="utf-8"))
    with cf.ThreadPoolExecutor(16) as ex:
        results = list(ex.map(crawl_company, comps))

    seen_path = P("data", "seen.json")
    first_run = not os.path.exists(seen_path)
    seen = json.load(open(seen_path)) if not first_run else {}
    jobs, cpub = [], []
    for c, js, status in results:
        for j in js:
            j["visto"] = seen.setdefault(j["id"], TODAY)
            j["nueva"] = (j["visto"] == TODAY) and not first_run
        jobs += js
        sal = [j["salario_eur"] for j in js if j["salario_eur"]]
        cpub.append({"nombre": c["nombre"], "dominio": c["dominio"], "pais": c["pais"], "sectores": c["sectores"], "inversores": c.get("inversores", []),
                     "modo": c.get("modo", "todo"), "ats": c.get("ats") if c.get("ats") in FETCH else None, "ats_detectado": c.get("ats"),
                     "estado": status, "vacantes": len(js), "con_salario": len(sal)})
    live = {j["id"] for j in jobs}
    closed = [k for k in seen if k not in live]
    json.dump({k: v for k, v in seen.items() if k in live}, open(seen_path, "w"))

    # histórico por empresa (para la evolución de vacantes abiertas)
    hist_path = P("data", "history.csv")
    new_file = not os.path.exists(hist_path)
    with open(hist_path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["fecha", "empresa", "vacantes"])
        for c in cpub:
            if c["ats"]:
                w.writerow([TODAY, c["nombre"], c["vacantes"]])
    hist = defaultdict(list)
    for r in csv.DictReader(open(hist_path, encoding="utf-8")):
        hist[r["empresa"]].append([r["fecha"], int(r["vacantes"])])
    for c in cpub:
        c["historico"] = hist.get(c["nombre"], [])[-26:]

    jobs.sort(key=lambda j: (j["publicado"] or "0", j["visto"]), reverse=True)
    reg = Counter(r for j in jobs for r in j["regiones"])
    pais = Counter(p for j in jobs for p in j["paises"])
    meta = {
        "actualizado": TODAY, "vacantes": len(jobs), "empresas_semilla": len(cpub), "empresas_rastreables": sum(1 for c in cpub if c["ats"]),
        "empresas_con_vacantes": sum(1 for c in cpub if c["vacantes"]), "nuevas": sum(j["nueva"] for j in jobs), "cerradas_desde_ultimo": len(closed),
        "por_region": dict(reg), "por_pais": dict(pais.most_common()), "por_sector": dict(Counter(s for j in jobs for s in j["sectores"])),
        "por_familia": dict(Counter(j["familia"] for j in jobs).most_common()), "por_nivel": dict(Counter(j["nivel"] for j in jobs).most_common()),
        "remotas": sum(j["remoto"] for j in jobs), "con_salario": sum(1 for j in jobs if j["salario_eur"]),
        "por_ats": dict(Counter(c["ats"] for c in cpub if c["ats"]).most_common()),
        "errores": [c["nombre"] for c in cpub if c["estado"].startswith("error")],
        "portales_inactivos": [c["nombre"] for c in cpub if c["estado"] == "portal inactivo"],
    }
    os.makedirs(P("site", "data"), exist_ok=True)
    with open(P("site", "data", "jobs.json"), "w", encoding="utf-8") as f:
        f.write("[\n" + ",\n".join(json.dumps(j, ensure_ascii=False, separators=(",", ":")) for j in jobs) + "\n]\n")
    with open(P("site", "data", "companies.json"), "w", encoding="utf-8") as f:
        f.write("[\n" + ",\n".join(json.dumps(c, ensure_ascii=False, separators=(",", ":")) for c in cpub) + "\n]\n")
    json.dump(meta, open(P("site", "data", "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(meta, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
