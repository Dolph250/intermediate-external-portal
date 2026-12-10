# RSA Geospatial Data Portal (public)

A separate, public website for visitors (researchers, students, businesses, other
institutions). It shows the datasets catalogued by the RSA team in GeoHub, lets visitors
create an account (with phone number), request access, and get their token once an RSA
admin or data steward approves the request in the internal GeoHub portal.

```
rsa_public_portal/
├── web/                      React + Vite site (no page refreshes)
│   ├── index.html  vite.config.ts  package.json  .env.example
│   ├── public/               rsa-logo.png, rsa-favicon.png, slides/*.jpg  (you add these)
│   ├── scripts/spa404.mjs    GitHub Pages deep-link fix
│   └── src/
│       ├── main.tsx  App.tsx            entry + routes
│       ├── services/  api.ts format.ts  every call to the API is here
│       ├── context/   Auth Theme Catalogue   signed-in user, dark mode, shared catalogue
│       ├── data/      themes.ts             theme colours, icons and photos
│       ├── components/ Header Footer HeroSlider DatasetCard ThemeMenu AccountMenu
│       │               ShareButtons CodeSnippets ChatWidget PasswordInput ...
│       ├── pages/     Home Datasets DatasetDetail About SignIn SignUp Profile NotFound
│       └── styles/    base.css layout.css components.css pages.css
├── server/
│   ├── public_api.py         the portal's API (FastAPI)
│   ├── schema.sql            visitor accounts + views + shares tables
│   ├── access_api.py         UPDATED shared queue: request source, phone, download totals
│   ├── passenger_wsgi.py     UPDATED: mounts /geohub/public
│   └── run_public_api.bat    local start
├── db/
│   ├── create_public_db.sql  database + role
│   ├── schema.sql
│   └── sync_catalogue_to_postgres.py   Collate descriptions -> PostgreSQL comments
├── patch_access_source.mjs   internal portal: "Internal" / "Public portal" label
├── DATABASE_SETUP.md         importing gisdb, creating the portal database
└── README.md
```


## Screenshots

Current screens are in [docs/screenshots](docs/screenshots/README.md) (file names and what each shows). Add a new picture there with the listed name; nothing else to change.

## Code layout (web/src)

| Folder | What goes there |
| --- | --- |
| `components/ui/` | Shared UI building blocks with props. `Button` (`variant`: `default`, `primary`, `outline`, `light`, `ghost`; `size`: `sm`, `md`, `lg`; `block`), `buttonClass({ ... })` for links that look like a button, `Modal` (`icon`, `title`, `sub`, `subtitle`, `lockScroll`, `onClose`), `Tabs` (`items`, `active`, `onChange`, `small`), `InputIcon` and `PasswordInput`. |
| `components/`, `pages/` | Feature components and pages. Keep each file under about 400 lines; split larger ones into focused components (e.g. `getdata/DataMap.tsx` + `LayersPanel.tsx` + `mapSetup.ts`, `AskData.tsx` + `askdata/AnswerParts.tsx`). |
| `types/` | Shared TypeScript types (`api.ts`, `catalogue.ts`, `gis.ts`, `ui.ts`); import from `../types`. |
| `constants/` | Fixed data and templates (themes, code snippets). |
| `utils/` | Small pure helpers (e.g. `themeOf`, `themeKey`). |
| `config/services.ts` | Every service address, read from the `.env` file. No URLs anywhere else. |
| `store/`, `services/` | Redux store and API calls; helpers that talk to the services. |
| `styles/` | `tailwind.css` (Tailwind, using the portal's colour variables) and the existing CSS, which is replaced by Tailwind component by component. |

Server (`server/`): `public_api.py` is the app and the catalogue rules (what is public). Split out of it:
`public_accounts.py` (sign-up, sign-in, password routes), `portal_auth.py` (passwords and sign-in tokens),
`portal_db.py` (the portal's own tables), `descriptions.py` (description text), `portal_settings.py`
(shared settings), `background.py` (e-mail after the answer). `uvicorn public_api:app` starts it as before.
`access_api.py` (Data access) is split the same way into `access_*.py` sections (pg, store, catalogue, requests,
read, geometry, downloads, packages), loaded with `_section()` where their code was; `access_api.<name>` still
works. `assistant_api.py` (the AI assistant) likewise: `assistant_*.py` sections (models, catalogue, engines,
answers, history, routes, ask). And `public_api.py` itself: `public_*.py` sections (names, catalogue, status,
usage, requests). The same for `data_package_*.py`, `dataset_package_*.py`, `map_routes_*.py`, `mailer_*.py`.
No server file is over 400 lines. Tests that replace a name in a split module use `tests/patching.py`
(`patch_everywhere`, or `patch_access` for access_api).

**Time zone.** Every time the portal records or shows is Rwanda time (CAT, UTC+2). The servers import
`server/rwanda_time.py` first (it sets the process and PostgreSQL session time zone, because Docker runs on
UTC); the web app formats dates with `inRwanda()` / `rwandaStamp()` from `web/src/utils/time.ts`.

## State and API calls

All global state (signed-in visitor, catalogue, theme) and every request to the servers go through
a Redux Toolkit store in `web/src/store/`, which applies the same security checks to every call.
See `web/src/store/README.md`.

## Pages

| Path | What it shows |
|---|---|
| `/` | Up/down hero slider (most viewed dataset per theme), figures, latest datasets, themes, most used |
| `/datasets` | Search, theme and source filters, sort (newest, most viewed, most downloaded, A-Z) |
| `/datasets/:fqn` | Description, tags, columns, downloads, views, shares, last update, share buttons; tabs Overview, Metadata, Preview, Get the data |
| `/signup`, `/signin` | Accounts with first/last name, email, phone, organisation, strong password |
| `/profile` | Overview, **My data access** (token appears once approved, with code in Python, Jupyter, curl, R, JavaScript), change password |
| `/about` | Mission, vision, how it works, terms |

Header: search box, **Browse data ▾** (sort + theme filter), About, light/dark switch, Sign in / Sign up or the account menu.
"Ask the data" chat: bottom-right; uses your local Ollama assistant; off when `VITE_ENABLE_CHAT=false`.

## Run locally

1. Database: see DATABASE_SETUP.md (creates `rsa_public_portal` on your PostgreSQL 18).
2. API: copy `server/public_api.py`, `server/schema.sql` and `server/run_public_api.bat` into
   `D:\dbinfra\geohub-portal` (next to `access_api.py` and `mailer.py`), set `OM_TOKEN` in the .bat, then:
   ```bat
   pip install fastapi uvicorn psycopg2-binary requests
   python public_api.py init-db
   run_public_api.bat
   ```
   Check http://localhost:8040/health -> `"database": "connected"`.
3. Site:
   ```bash
   cd rsa_public_portal/web
   cp .env.example .env.local
   npm install
   npm run dev            # http://localhost:5180
   ```
   The site is TypeScript: `npm run typecheck` checks it, and `npm run build` / `npm run deploy`
   run that check first (types live in `web/src/store/types.ts`, see `web/src/store/README.md`).

## Publish

- **API** (cPanel, same server as GeoHub): see DATABASE_SETUP.md, "On the server".
- **Site** (GitHub Pages): create a public repo `Dolph250/rsa-data-portal`, then in `web/.env.local`
  (or `.env.production`):
  ```
  VITE_PUBLIC_API=https://parking.wheelsgaming.com/geohub/public
  VITE_ACCESS_API=https://parking.wheelsgaming.com/geohub/access
  VITE_ENABLE_CHAT=false
  VITE_BASE=/rsa-data-portal/
  ```
  ```bash
  npm run deploy         # https://dolph250.github.io/rsa-data-portal/
  ```
