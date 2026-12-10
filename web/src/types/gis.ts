// Maps, rasters and downloads (src/components/getdata, src/services/mapPages.ts).

/** One raster band's values. */
export type BandArray = ArrayLike<number>

export interface BandStats { min: number; max: number; lo: number; hi: number; unique: number[] | null }

export interface RasterSource {
  name: string
  width: number; height: number              // size of the pixels held here (may be an overview)
  fullWidth: number; fullHeight: number      // size of the original image
  bands: BandArray[]
  bandNames: string[]
  noData: number | null
  bbox: number[]                             // [minX, minY, maxX, maxY] in the image's own CRS
  crsLabel: string
  toLonLat: (x: number, y: number) => number[]
  fromLonLat: (lon: number, lat: number) => number[]
  stats: BandStats[]
  palette: Map<number, number[]> | null      // colour table stored in the GeoTIFF (paletted images)
  pixelType: string
}

export type RenderMode = 'rgb' | 'single' | 'unique'

export interface RasterStyle {
  mode: RenderMode
  rgb: number[]          // band indexes (0-based) for red, green, blue
  band: number           // band index for single / unique
  ramp: string
  stretch: 'percent' | 'minmax'
  hideZero: boolean
}

export interface Rendered {
  url: string
  bounds: [[number, number], [number, number]]   // [[south, west], [north, east]]
  legend: { kind: 'ramp'; colors: string; lo: number; hi: number }
    | { kind: 'classes'; items: { value: number; color: string }[] }
    | { kind: 'rgb'; bands: string[] }
}

export interface MapPage { features: any[]; fields?: string[]; numberMatched?: number | null; next?: string | null }

export interface DownloadFormat { id: string; label: string; ext: string; about: string; available?: boolean; native?: boolean; reason?: string }

// Progress of a download: 'preparing' while the server builds the file (size unknown yet),
// then 'downloading' with bytes received / total.
export interface DownloadProgress { phase: 'preparing' | 'downloading'; loaded?: number; total?: number }

// What /geo/map/info says about an image (map_routes.py, as on the internal portal)
export interface GeoInfo {
  fqn: string; kind: string; service?: 'image' | 'map' | 'postgis'; extent?: number[] | null
  bands: { index: number; name: string }[]; defaultBands: number[]; presets: { label: string; bands: number[] }[]
  canChooseBands: boolean; note?: string; sourceLabel?: string
}

// One entry in the Visualize map's Layers panel (DataMap.tsx)
export interface DataMapLayer {
  id: string
  name: string
  kind: 'vector' | 'raster'
  origin: 'dataset'
  visible: boolean
  opacity: number
  color?: string
  count?: number
  geomTypes?: string
  src?: RasterSource
  geo?: GeoInfo                  // drawn by the server (internal portal's method): bands, stretch
  bands?: number[]
  stretch?: string
  style?: RasterStyle
  legend?: Rendered['legend']
}
