// Readable captions for data fields (map pop-ups, tables): the column's display name in the catalogue,
// else its first glossary term, else the field name made readable (manhole_type -> Manhole type).
// The raw field name stays available as a tooltip.
export type ColumnInfo = { name: string; displayName?: string | null; glossary?: { name?: string }[] }

export const humanize = (name: string) => {
  const s = String(name || '').replace(/[_]+/g, ' ').replace(/([a-z])([A-Z])/g, '$1 $2').trim()
  return s ? s.charAt(0).toUpperCase() + s.slice(1).toLowerCase() : name
}

export function captionsFor(columns?: ColumnInfo[] | null): (field: string) => string {
  const by = new Map<string, string>()
  for (const c of columns || []) {
    const label = c.displayName || c.glossary?.[0]?.name
    if (c?.name && label) by.set(c.name.toLowerCase(), label)
  }
  return (field: string) => by.get(String(field).toLowerCase()) || humanize(field)
}
