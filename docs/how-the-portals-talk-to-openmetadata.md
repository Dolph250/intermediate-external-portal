# How the two portals talk to OpenMetadata (Collate)

**Short version:** neither browser app ever calls OpenMetadata directly. Each browser app calls **our own Python server**. That server holds the OpenMetadata token (`OM_URL` / `OM_TOKEN`, or `OM_PROFILE`), calls OpenMetadata's REST API (`/api/v1/...`), reshapes the answer and sends it back. The token never reaches a browser.

```
Browser (React)                     Our server (FastAPI, Python)                 OpenMetadata / Collate
───────────────                     ────────────────────────────                 ─────────────────────
fetch(BASE + "/explore")   ──────▶  catalogue_api.py  explore()      ──────▶     GET /api/v1/tables?fields=...
                                       om("/tables", ...)                         (Bearer OM_TOKEN)
          ◀──── JSON {tables:[...]} ◀── reshape: title, theme, owners ◀─────────  JSON {data:[...], paging}
```

The actual rows of data (features, CSV, GeoTIFF) do **not** come from OpenMetadata. They come from PostgreSQL/PostGIS or ArcGIS (GeoHub / ArcGIS Online), read by `access_api.py` or `map_routes.py`. OpenMetadata only tells the server *where* the data is: its FQN and custom properties such as `agolItemId` and `agolUrl`.

---

## 1. Internal portal (`datagovernance-rsa`, GeoHub Catalogue)

### Where the code is

| Layer | File | What it does |
|---|---|---|
| Server addresses | `web/src/config/services.ts` | `BASE` = `VITE_PORTAL_API` (e.g. `https://parking.wheelsgaming.com/geohub/catalogue/portal-api`), plus `ACCESS`, `MAPS`, `ASSISTANT` and `omUrl()` |
| How a request is built | `web/src/store/requests.ts` | `portalGet` / `portalSend` (catalogue_api), `authReq` (sign-in cookie), `accessGetReq` (access_api), `omReq` (OpenMetadata pass-through) |
| How it is sent | `web/src/store/baseQuery.ts` | `fetch`, timeouts, and turning `{"detail": ...}` into an error message |
| Which calls exist | `web/src/store/endpoints/*.ts` | `catalogue.ts`, `members.ts` (teams, users, roles), `governance.ts`, `quality.ts`, `customProperties.ts`, `geohub.ts`, `access.ts` ... (RTK Query) |
| Plain functions pages use | `web/src/api/*.ts` | e.g. `getExplore()`, `getDataset(fqn)`, `editDataset(fqn, changes)`, `createOrUpdateTeam(team)` |
| The server | `server/catalogue_api.py` | every `/portal-api/...` route. `om()` (GET) and `om_send()` (PUT/PATCH/DELETE) are the only places that call OpenMetadata |
| Which OpenMetadata | `server/om_profile.py`, `server/om_target.py` | `OM_PROFILE` (collate / local / public); `OBS_OM_URL` for observability |
| Who may do what | `server/auth_api.py` | session cookie, roles; `CATALOGUE_RULES` decides which writes need which right |
| GeoHub cataloguing | `server/geohub_catalogue.py` | `/geohub/services`, `/geohub/catalogue` (reads GeoHub with *your* GeoHub sign-in, writes tables to OpenMetadata) |
| Data itself | `server/access_api.py`, `server/map_routes.py`, `server/maps_api.py` | rows, maps and downloads from PostGIS / ArcGIS |

### A read: Explore page

1. `pages/Explore.tsx` → `getExplore()` → `GET {BASE}/explore`.
2. `catalogue_api.py explore()` → `all_tables("owners,tags,domains,extension")`, which calls `GET {OM}/tables?fields=owners,tags,domains,extension&limit=500&after=...` page by page.
3. OpenMetadata answers with entities:
   ```json
   {"data": [{"fullyQualifiedName": "RSA_GeoHub_Enterprise.geohub.layers.Electricity_Transformer",
              "tags": [{"tagFQN": "Theme.Electricity"}], "owners": [...],
              "extension": {"isReady": ["True"], "agolItemId": "..."}}],
    "paging": {"after": "..."}}
   ```
4. The server turns that into what the page needs (cached 60 s):
   ```json
   {"tables": [{"fqn": "...Electricity_Transformer", "title": "Distribution transformers — Rwanda",
                "theme": "Electricity", "owners": ["EO_Team"], "ready": true, "kind": "vector", "sharing": "public"}]}
   ```

### A write: Edit / catalogue a dataset

1. `components/EditModal.tsx` → `editDataset(fqn, {description, tags, owners, extension...})` → `PATCH {BASE}/dataset/{fqn}`.
2. `auth_api.py` checks the session cookie: the user needs the `editMetadata` right.
3. `catalogue_api.py edit_dataset()` reads the table (`GET {OM}/tables/name/{fqn}?fields=tags,owners,extension`), builds a **JSON Patch** (`[{"op":"add","path":"/description","value":"..."}]`) and sends `PATCH {OM}/tables/{id}` with `Content-Type: application/json-patch+json`.
4. OpenMetadata answers with the updated table, and the server sends back the new detail.

### Settings pages (teams, users, roles, policies)

- **Typed routes:** `/portal-api/teams` (POST → `PUT {OM}/teams`), `/teams/{id}/update` (→ `PATCH {OM}/teams/{id}`), `/organization` and `/roles`.
- **Everything else** goes through the pass-through `/portal-api/om/{path}`. The browser sends `omReq('/api/v1/services/databaseServices')`; the server forwards it to `{OM}/services/databaseServices` with its own token and returns OpenMetadata's JSON unchanged. That's why those pages look like OpenMetadata's own UI.

### Errors

The server answers `{"detail": "<sentence>"}` with a status code. `baseQuery.ts` shows the `detail` text. Since this version, unexpected server errors also carry CORS headers, so the page shows the sentence instead of "Failed to fetch".

---

## 2. Public portal (`rsa_external_portal`, Geospatial Data Portal)

### Where the code is

| Layer | File | What it does |
|---|---|---|
| Server addresses | `web/src/config/services.ts` | `API` = `VITE_PUBLIC_API` (public_api.py), `ACCESS_API`, `ASSISTANT` |
| Requests | `web/src/store/requests.ts`, `web/src/store/baseQuery.ts` | `publicReq(path, {auth})`: adds the portal sign-in token when `auth` is set |
| Calls | `web/src/store/endpoints/catalogue.ts`, `services/api.ts` | `getDatasets`, `getDataset`, `getSample`, `getMapLayer`, `rasterUrl`, `countView`, `countShare` |
| Shared state | `web/src/store/slices/catalogueSlice.ts`, `context/CatalogueContext.tsx` | loads `/datasets` once, refreshes every minute |
| Which datasets show | `web/src/services/publicRule.ts` | only datasets classified **Public** (from the server, or the snapshot below) |
| Snapshot of extra metadata | `web/scripts/export-metadata.mjs` → `public/catalogue-metadata.json` | run at build time and by the 15-minute GitHub workflow: Public datasets' allowed custom properties and Public columns |
| The server | `server/public_api.py` | `_om()` is its only OpenMetadata call; `/datasets`, `/datasets/{fqn}`, `/sample`, `/map`, `/raster`, `/stats`, `/themes`, plus sign-up/sign-in and `/me/access` |
| Data itself | `server/access_api.py`, `server/map_routes.py`, `server/data_package.py` | previews, maps, downloads, API tokens, data requests |

### A read: the dataset list

1. `catalogueSlice.loadCatalogue` → `GET {API}/datasets` (and `/stats`).
2. `public_api.py` reads every table of the published schemas (`GET {OM}/tables?databaseSchema=...&fields=owners,tags,columns,extension`), cached `PUBLIC_CACHE_SECONDS` (30 s). If Collate is down, the last good copy is kept.
3. **It drops** anything not allowed out: tagged Internal / Confidential / Sensitive, `isReady = No`, not shared publicly in ArcGIS, or not classified Public. Private custom properties and non-Public columns are removed too (`dataset_package.public_properties`, `access_api.hidden_columns`).
4. The answer is small, safe rows:
   ```json
   {"datasets": [{"fqn": "...", "title": "Bus stops", "theme": "Transport", "summary": "...",
                  "views": 12, "downloads": 3, "hasMap": true, "published": true}]}
   ```

### A dataset page, preview, map and download

- **Dataset page:** `GET {API}/datasets/{fqn}` → `GET {OM}/tables/name/{fqn}?fields=columns,tags,owners,extension,profile`. It returns the description, Public columns, units and public custom properties (the Metadata tab).
- **Preview and map:** `GET {API}/datasets/{fqn}/sample` and `/map`. The server finds the source from the catalogue entry (`agolItemId` → ArcGIS query; otherwise PostGIS `schema.table`) and returns at most a few rows, or GeoJSON in EPSG:4326 (empty geometries dropped).
- **Image:** `GET {API}/datasets/{fqn}/raster` → a small GeoTIFF read from ArcGIS `exportImage` / `export`, drawn in the browser (`getdata/gis.ts`).
- **Download / API:** after a request is approved, `access_api.py` issues a token. `GET {ACCESS_API}/data/{fqn}?token=...` returns rows; `/download/{fmt}` returns a zip with the data, `metadata.json` and README.

---

## 3. Comparing the two

| | Internal portal | Public portal |
|---|---|---|
| Who uses it | RSA staff, signed in | Anyone; sign-in only for data requests |
| OpenMetadata access | Read **and write** (edit, tag, teams, tests), through `catalogue_api.py` and the `/om` pass-through | **Read only**, through `public_api.py`; never the pass-through |
| What it shows | Every table, with all custom properties and every column | Only Public datasets, allowed properties and Public columns |
| Token | Server `OM_TOKEN` (needs edit / admin rights for Settings) | Server `OM_TOKEN` (read is enough); `export-metadata.mjs` uses one at build time |
| Data rows | `access_api.py`, `map_routes.py` (PostGIS / ArcGIS) | The same servers, with tokens and the Public rule |

## 4. Tracing a call yourself

1. In Chrome, open DevTools › Network › Fetch/XHR and click the request. The **URL** shows which route was called (e.g. `/portal-api/geohub/services`); the **Response** shows the JSON or the `detail` sentence.
2. Find that route in the server: search for `"/geohub/services"` in `server/*.py`. The function under the decorator shows which `om(...)` calls it makes.
3. To see what OpenMetadata itself answers, use the same path on its API docs (`{OM}/swagger.html` on your local OpenMetadata) with your token.
