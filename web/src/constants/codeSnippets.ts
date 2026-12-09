// Ready-to-paste code for a dataset with an approved access token (shown by CodeSnippets.tsx).
// Images (rasters) use imageSnippets() in services/imagery.ts instead.
export const tableSnippets = (base: string, fqn: string, token: string): Record<string, string> => ({
  Python: `import requests

TOKEN = "${token}"
url = "${base}/data/${fqn}"

r = requests.get(url, params={"token": TOKEN, "page": 1, "limit": 1000}, timeout=60)
r.raise_for_status()
payload = r.json()
print(payload["pagination"])
rows = payload["data"]`,
  'Jupyter (browser)': `from pyodide.http import pyfetch

TOKEN = "${token}"
url = "${base}/data/${fqn}?token=" + TOKEN + "&page=1&limit=1000"
payload = await (await pyfetch(url)).json()
print(payload["pagination"]); rows = payload["data"]`,
  curl: `curl "${base}/data/${fqn}?token=${token}&page=1&limit=100"
curl -OJ "${base}/data/${fqn}/download.csv?token=${token}"`,
  R: `library(httr); library(jsonlite)
res <- GET("${base}/data/${fqn}", query = list(token = "${token}", page = 1, limit = 1000))
df <- fromJSON(content(res, "text"))$data`,
  JavaScript: `const url = new URL("${base}/data/${fqn}")
url.search = new URLSearchParams({ token: "${token}", page: 1, limit: 100 })
const { data, pagination } = await (await fetch(url)).json()`,
})
