# Cantera

Buscador de empleo en startups de salud, longevidad, IA y quantum de Iberia y
Latinoamérica. Proyecto unipersonal: una lista de empresas, un rastreador
semanal y una web estática. Sin servidor ni base de datos.

## Estructura

| Ruta | Qué es |
|---|---|
| `data/seed.psv` | Lista de startups: nombre, dominio, país, sectores, inversores, modo. **Aquí se añaden empresas.** |
| `data/companies.json` | La lista anterior más el portal de empleo detectado para cada una. |
| `crawler/discover.py` | Abre la web de cada empresa y localiza su portal de empleo (ATS). |
| `crawler/guess.py` | Segunda pasada: prueba identificadores probables en cada ATS y valida que el portal es de esa empresa. |
| `crawler/ats.py` | Un adaptador por ATS (Greenhouse, Lever, Ashby, Workable, Teamtailor, Personio, Recruitee, SmartRecruiters, BambooHR, Gupy, InHire, Factorial, Pinpoint). |
| `crawler/crawl.py` | Rastreo semanal: descarga, normaliza, clasifica y escribe `site/data/*.json`. |
| `data/seen.json`, `data/history.csv` | Memoria entre rastreos: primera vez que se vio cada vacante y vacantes abiertas por empresa y semana. |
| `site/` | La web. `index.html` más `data/`. Se puede servir desde cualquier hosting estático. |
| `.github/workflows/semanal.yml` | Ejecuta el rastreo cada lunes y guarda los datos en el repositorio. |

## Puesta en marcha

```bash
pip install -r requirements.txt
python crawler/discover.py   # unos 5 minutos; solo al añadir empresas
python crawler/guess.py      # unos 10 minutos
python crawler/crawl.py      # 1 minuto; es lo que se repite cada semana
python -m http.server -d site 8000
```

## Automatización semanal

1. Sube esta carpeta a un repositorio de GitHub.
2. Conecta el repositorio a Netlify, Vercel o GitHub Pages con `site/` como carpeta pública.
3. El flujo `semanal.yml` rastrea cada lunes, guarda los datos y el hosting vuelve a publicar la web.

Coste: 0 € al mes dentro de los planes gratuitos de GitHub Actions y del hosting, más el dominio.

## Añadir empresas

Una línea por empresa en `data/seed.psv`:

```
Nombre|dominio.com|ES|salud,ia|Inversor A;Inversor B|todo
```

- `sectores`: `salud`, `longevidad`, `ia`, `quantum`.
- `modo`: `todo` incluye todas sus vacantes; `filtro` solo las de IA, datos o salud (para tecnológicas generalistas).
- Si el detector no encuentra el portal, se puede fijar a mano en `data/companies.json` (`ats` y `slug`).

## Criterios de rastreo

- Solo se leen los canales públicos que cada ATS ofrece para incrustar ofertas (JSON, RSS o XML).
- No se rastrea LinkedIn ni portales con muro de acceso.
- Cada vacante enlaza a la oferta original; no se aloja el proceso de candidatura.
- Antes de abrir el producto al público conviene revisar los términos de uso de cada ATS y ofrecer a las empresas una vía de baja.
