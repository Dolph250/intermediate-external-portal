# Public portal state and API calls (Redux Toolkit)

All global state and every request to the servers go through one Redux store.

```
src/config/services.js     where the services are (API, ACCESS_API, ASSISTANT) and the visitor's token
src/store/index.js         the store: state.auth, state.catalogue, state.theme, state.api
src/store/baseQuery.js     the ONE function that sends requests (+ secureFetch for file downloads)
src/store/requests.js      how each service is called (address, headers, error wording)
src/store/api.js           the Redux Toolkit Query "api" slice + call() for code outside React
src/store/endpoints/       catalogue.js, accounts.js, access.js, assistant.js
src/store/slices/          authSlice (signed-in visitor), catalogueSlice (datasets, stats), themeSlice
src/services/api.js        the functions pages import (getDatasets, signIn, ...): same names as before
src/context/*.jsx          useAuth(), useCatalogue(), useTheme(): same hooks as before, now reading Redux
```

## Old -> new

| Before | Now |
| --- | --- |
| `AuthContext` (`useState` user / ready) | `state.auth` - `slices/authSlice.js`; `useAuth()` unchanged |
| `CatalogueContext` (`useState` datasets / stats) | `state.catalogue` - `slices/catalogueSlice.js`; `useCatalogue()` unchanged |
| `ThemeContext` (`useState` dark) | `state.theme` - `slices/themeSlice.js`; `useTheme()` unchanged |
| `fetch` in services/api.js, MapModal, zipDownload | only in `store/baseQuery.js` (`secureFetch` for ZIP / CSV files) |

## Security rules (baseQuery.js), applied to every request
- only the portal's own services (`SERVICE_ORIGINS`); anything else is refused before it is sent, so
  the visitor's token can never go to another site;
- only http(s); no `user:password@` in addresses; no cookies (the portal uses a Bearer token);
- `cache: 'no-store'`; 30 s timeout (assistant and downloads 120 s);
- server error text is stripped of HTML and shortened before it is shown.

Redux does not send requests itself: Redux Toolkit Query calls the browser's built-in `fetch`
inside `baseQuery.js`. What changed is that there is now one place where every request is checked.
File downloads are not app state, so they use `secureFetch` (same checks) and stay out of Redux.

## Using it in a component (new code)
```jsx
import { catalogueApi } from '../store/endpoints/catalogue'
const { data, isLoading, error } = catalogueApi.useGetDatasetQuery([fqn])
```
