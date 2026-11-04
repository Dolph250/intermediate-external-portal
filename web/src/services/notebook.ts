// GeoHub → JupyterLite starter notebook
// Every Python cell lives INSIDE a JavaScript template string (backticks).

// Same data-access API as the rest of the site (VITE_ACCESS_API); the live server otherwise.
const ACCESS_BASE = (import.meta.env.VITE_ACCESS_API || 'https://parking.wheelsgaming.com/geohub/access').replace(/\/$/, '')
const DATA_API = `${ACCESS_BASE}/data`
import { imageConnectionCell, imageNotebookCells, type DataKind } from './imagery'
export { ACCESS_BASE }

const code = (source: string, geohub?: string) => ({
  cell_type: 'code',
  execution_count: null,
  outputs: [],
  source,
  metadata: geohub ? { geohub } : {},
})

const md = (source: string) => ({ cell_type: 'markdown', metadata: {}, source })

export function connectionCell(fqn: string, token: string, kind: DataKind = 'table') {
  // an image (raster) has no rows: its notebook downloads the GeoTIFF instead
  if (kind === 'raster') return imageConnectionCell(ACCESS_BASE, fqn, token)
  return code(
`# GeoHub connection: this cell is refreshed automatically with your current token
import pandas as pd
from pyodide.http import pyfetch

TOKEN = ${JSON.stringify(token)}
DATASET_URL = ${JSON.stringify(`${DATA_API}/${fqn}`)}

async def load_data(limit=1000):
    async def get(page):
        r = await pyfetch(f"{DATASET_URL}?token={TOKEN}&page={page}&limit={limit}")
        if not r.ok:
            raise RuntimeError(f"HTTP {r.status}: {await r.string()}")
        return await r.json()
    first = await get(1)
    rows = list(first["data"])
    for p in range(2, first["pagination"]["pages"] + 1):
        rows += (await get(p))["data"]
    print(f"Loaded {len(rows)} of {first['pagination']['total']} rows")
    return pd.DataFrame(rows)`,
    'connection',
  )
}

export function buildNotebook(fqn: string, token: string, title: string, kind: DataKind = 'table') {
  if (kind === 'raster') {
    return {
      nbformat: 4, nbformat_minor: 4,
      metadata: { kernelspec: { name: 'python', display_name: 'Python (Pyodide)', language: 'python' } },
      cells: imageNotebookCells(ACCESS_BASE, fqn, token, title),
    }
  }
  return {
    nbformat: 4,
    nbformat_minor: 4,
    metadata: {
      kernelspec: { name: 'python', display_name: 'Python (Pyodide)', language: 'python' },
    },
    cells: [
      md(
`# ${title}
Source: Rwanda Space Agency GeoHub, \`${fqn}\`.

The cells run by themselves when this notebook opens: the first rows, a summary, a chart and a map. Run a cell again with **Shift + Enter**. Edit anything; your notebook is saved in this browser.`),

      connectionCell(fqn, token),

      code(
`# The data, read with your token (runs automatically when the notebook opens)
df = await load_data()
print(f"{len(df):,} rows x {len(df.columns)} columns")
df.head(20)`),

      code(`df.describe(include="all").T`),

      code(
`import matplotlib.pyplot as plt
cols = {c.lower(): c for c in df.columns}
lat = next((cols[k] for k in ("lat", "latitude", "y") if k in cols), None)
lon = next((cols[k] for k in ("lon", "lng", "long", "longitude", "x") if k in cols), None)
if lat and lon:
    df.plot.scatter(x=lon, y=lat, s=8, figsize=(7, 7), title="Locations")
else:
    df.select_dtypes("number").hist(figsize=(10, 6))
plt.tight_layout()
plt.show()`),

      code(
`# Interactive map (folium): the dataset's own geometry - points, lines or polygons -
# read with your token; datasets with latitude / longitude columns are drawn from those
%pip install folium
import json, folium
from pyodide.http import pyfetch

async def load_geojson():
    r = await pyfetch(f"{DATASET_URL}/download.geojson?token={TOKEN}")
    if not r.ok:
        print(f"No geometry from the server (HTTP {r.status}).")
        return None
    return json.loads(await r.string())

gj = await load_geojson()
feats = [f for f in ((gj or {}).get("features") or []) if f.get("geometry")]
m = folium.Map(location=[-1.95, 30.06], zoom_start=8, tiles="OpenStreetMap")
if feats:
    gj = {"type": "FeatureCollection", "features": feats}
    keys = [k for k in (feats[0].get("properties") or {}) if all(k in (f.get("properties") or {}) for f in feats[:200])][:6]
    try:
        tip = folium.GeoJsonTooltip(fields=keys) if keys else None
    except Exception:
        tip = None
    layer = folium.GeoJson(gj, name=${JSON.stringify(title)},
                           style_function=lambda f: {"color": "#0079A8", "weight": 2, "fillOpacity": 0.3},
                           marker=folium.CircleMarker(radius=4, fill=True, color="#0079A8", fill_opacity=0.9),
                           tooltip=tip)
    layer.add_to(m)
    m.fit_bounds(layer.get_bounds())
    print(f"{len(feats):,} features on the map")
    display(m)
elif lat and lon:
    pts = df.dropna(subset=[lat, lon])
    for _, r in pts.iterrows():
        folium.CircleMarker([r[lat], r[lon]], radius=4, popup=str(r.iloc[0])).add_to(m)
    m.fit_bounds([[pts[lat].min(), pts[lon].min()], [pts[lat].max(), pts[lon].max()]])
    display(m)
else:
    print("This dataset has no geometry or latitude / longitude columns to map.")`),

      md(
`## Your analysis
Add cells below. Install extra libraries with \`%pip install plotly seaborn\`.`),

      code(''),
    ],
  }
}