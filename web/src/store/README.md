# Public portal state and API calls (Redux Toolkit)

All global state and every request to the servers go through one Redux store.

```
src/config/services.ts     where the services are (API, ACCESS_API, ASSISTANT) and the visitor's token
src/store/index.ts         the store: state.auth, state.catalogue, state.theme, state.api
src/store/baseQuery.ts     the ONE function that sends requests (+ secureFetch for file downloads)
src/store/requests.ts      how each service is called (address, headers, error wording)
src/store/api.ts           the Redux Toolkit Query "api" slice + call() for code outside React
src/store/endpoints/       catalogue.ts, accounts.ts, access.ts, assistant.ts
src/store/slices/          authSlice (signed-in visitor), catalogueSlice (datasets, stats), themeSlice
src/services/api.ts        the functions pages import (getDatasets, signIn, ...): same names as before
src/context/*.tsx          useAuth(), useCatalogue(), useTheme(): same hooks as before, now reading Redux
```

## Old -> new

| Before | Now |
| --- | --- |
| `AuthContext` (`useState` user / ready) | `state.auth` - `slices/authSlice.ts`; `useAuth()` unchanged |
| `CatalogueContext` (`useState` datasets / stats) | `state.catalogue` - `slices/catalogueSlice.ts`; `useCatalogue()` unchanged |
| `ThemeContext` (`useState` dark) | `state.theme` - `slices/themeSlice.ts`; `useTheme()` unchanged |
| `fetch` in services/api.ts, MapModal, zipDownload | only in `store/baseQuery.ts` (`secureFetch` for ZIP / CSV files) |

## Security rules (baseQuery.ts), applied to every request
- only the portal's own services (`SERVICE_ORIGINS`); anything else is refused before it is sent, so
  the visitor's token can never go to another site;
- only http(s); no `user:password@` in addresses; no cookies (the portal uses a Bearer token);
- `cache: 'no-store'`; 30 s timeout (assistant and downloads 120 s);
- server error text is stripped of HTML and shortened before it is shown.

Redux does not send requests itself: Redux Toolkit Query calls the browser's built-in `fetch`
inside `baseQuery.ts`. What changed is that there is now one place where every request is checked.
File downloads are not app state, so they use `secureFetch` (same checks) and stay out of Redux.

## Using it in a component (new code)
```jsx
import { catalogueApi } from '../store/endpoints/catalogue'
const { data, isLoading, error } = catalogueApi.useGetDatasetQuery([fqn])
```

## TypeScript

The whole portal is TypeScript (`.ts` for logic, `.tsx` for components). The store, requests and API
functions are typed; the pages are type-checked in non-strict mode for now (see `tsconfig.json`).

```
src/store/types.ts     Req (one request), ApiError, HttpError, User, Dataset
src/store/index.ts     RootState and AppDispatch, taken from the store itself
src/store/hooks.ts     useAppDispatch() / useAppSelector() - use these, not useDispatch / useSelector
src/vite-env.d.ts      the VITE_* settings read from .env
```

```
npm run typecheck      checks the portal (tsconfig.json) and vite.config.ts (tsconfig.node.json)
npm run build          runs typecheck first, so a type error stops the build and the deploy
```
