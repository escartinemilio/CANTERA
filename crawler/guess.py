"""Segunda pasada: para empresas sin ATS detectado en su web, prueba slugs
probables en los ATS con API pública y valida que el portal es de esa empresa.
Actualiza data/companies.json (campo 'origen': web | adivinado)."""
import json, re, unicodedata, concurrent.futures as cf, sys
sys.path.insert(0, "crawler")
from ats import board_identity, FETCH

GUESS_ATS = ["greenhouse", "ashby", "workable", "lever", "teamtailor", "personio", "recruitee", "smartrecruiters", "gupy"]

def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", s)

def cands(c):
    name = re.sub(r"\(.*?\)", "", c["nombre"]).strip()
    a = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    root = c["dominio"].split(".")[0]
    out = [norm(name), re.sub(r"[^a-z0-9]+", "-", a).strip("-"), root, root.replace("-", "")]
    n, tld = norm(name), c["dominio"].split(".")[-1]
    parts = c["dominio"].split(".")
    out += [norm(c["dominio"]), "-".join(parts[:2]) if len(parts) >= 2 else root]
    for b in dict.fromkeys([n, root.replace("-", "")]):
        out += [b + "ai", b + "-ai", b + "health", b + "-health", b + "hq", "join" + b, "get" + b, b + "careers", b + "-careers", b + "jobs", b + "saude", b + "salud", b + "1", b + "-2", b + "inc", b + "tech", b + "labs"]
    return [x for x in dict.fromkeys(out) if len(x) >= 3]

def try_company(c):
    if c["nombre"] in ("iClinic", "Birdie", "Neolife", "Stratio", "Sensei", "SpliceBio"):
        c["ats"] = c["slug"] = c["origen"] = None; c["excluido_guess"] = True; return c
    if c.get("ats") in FETCH:
        c.setdefault("origen", "web"); return c
    nn, dom = norm(re.sub(r"\(.*?\)", "", c["nombre"])), c["dominio"].lower()
    for slug in cands(c):
        for ats in GUESS_ATS:
            ident = board_identity(ats, slug)
            if not ident: continue
            bname, evidence = ident
            strong = dom in (evidence or "").lower()
            bn = norm(bname)
            SUF = {"", "ai", "health", "group", "inc", "sl", "sa", "labs", "technologies", "tech", "io", "hq", "saude", "salud", "global", "brasil", "mexico", "spain", "computing", "therapeutics", "medical", "care"}
            name_ok = bool(bn) and ((bn.startswith(nn) and bn[len(nn):] in SUF) or (nn.startswith(bn) and len(bn) >= 5 and nn[len(bn):] in SUF))
            if strong or (name_ok and len(nn) >= 6):
                c["ats"], c["slug"], c["origen"] = ats, slug, "adivinado"
                c["validacion"] = "dominio en ofertas" if strong else f"nombre del portal: {bname}"
                return c
    c["origen"] = None
    return c

if __name__ == "__main__":
    cs = json.load(open("data/companies.json"))
    with cf.ThreadPoolExecutor(24) as ex:
        res = list(ex.map(try_company, cs))
    json.dump(res, open("data/companies.json", "w"), ensure_ascii=False, indent=1)
    for r in res:
        if r.get("origen") == "adivinado": print(r["nombre"], "|", r["ats"], r["slug"], "|", r["validacion"])
    print("rastreables:", sum(r.get("ats") in FETCH for r in res), "de", len(res))
