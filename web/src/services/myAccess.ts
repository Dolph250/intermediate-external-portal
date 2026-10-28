// Which of my requests opens this dataset? An API token request names one dataset
// ("dataset"); an approved data request (Request data) can carry several ("datasets").
// A live token wins; otherwise the newest request for it (pending, declined…).
const covers = (r: any, fqn: string) =>
  r.dataset === fqn || (r.datasets || []).some((x: any) => (x?.fqn ?? x) === fqn)

export function accessFor(requests: any[] = [], fqn: string) {
  const mine = requests.filter((r) => covers(r, fqn))
  return mine.find((r) => r.token && r.status === 'approved') || mine.find((r) => r.kind !== 'package') || null
}
