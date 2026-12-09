// The catalogue as the portal sees it: visitors, datasets, their public snapshot and store state.

/** A signed-in visitor (GET /auth/me). */
export interface User {
  email: string
  name?: string
  firstName?: string
  lastName?: string
  organisation?: string
  phone?: string
  [key: string]: unknown
}

/** A published dataset as listed by GET /datasets (more fields come per dataset). */
export interface Dataset {
  fqn: string
  name?: string
  theme?: string
  [key: string]: any
}

export type DataKind = 'raster' | 'vector' | 'table'

export type SnapProp = { key: string; label: string; value: string; group?: string; hint?: string | null }

export type SnapTerm = { name: string; fqn?: string; description?: string }

export type SnapDataset = { title?: string; classification?: string; properties: SnapProp[]; glossary?: SnapTerm[];
  columns: Record<string, { tags?: string[]; glossary?: SnapTerm[]; properties?: SnapProp[] }> }

export type Snapshot = { generatedAt?: string; datasets: Record<string, SnapDataset> }

export interface CatalogueState { datasets: Dataset[]; stats: any; loading: boolean; error: string | null }

/** quiet: refresh in the background without showing the loader */
export type LoadOpts = { quiet?: boolean } | void

export interface AuthState { user: User | null; ready: boolean }
