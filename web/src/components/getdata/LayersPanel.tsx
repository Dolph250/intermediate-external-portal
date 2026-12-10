import { useEffect, useState } from 'react'
import Icon from '../Icon'
import { loadGis, num } from './mapSetup'
import type { DataMapLayer, RasterStyle, Rendered } from '../../types/gis'

// The Layers panel beside the Visualize map: show/hide, zoom to, transparency, colour, and for
// images the legend, symbology and bands. DataMap.tsx owns the map; this only shows and asks.
export interface LayersPanelProps {
  layers: DataMapLayer[]
  status: string
  open: string | null
  setOpen: (id: string | null) => void
  setVisible: (l: DataMapLayer, v: boolean) => void
  setOpacity: (l: DataMapLayer, v: number) => void
  setColor: (l: DataMapLayer, c: string) => void
  setStyle: (l: DataMapLayer, p: Partial<RasterStyle>) => void
  setGeoBands: (l: DataMapLayer, bands: number[], stretch: string) => void
  fitTo: (ids?: string[]) => void
}

export default function LayersPanel({ layers, status, open, setOpen, setVisible, setOpacity, setColor, setStyle, setGeoBands, fitTo }: LayersPanelProps) {
  return (
    <aside className="gis-panel" aria-label="Layers">
      <div className="gis-panel-head">
        <b><Icon name="layers" size={18} /> Layers</b>
      </div>

      {!layers.length && <p className="muted small gis-empty">{status === 'loading' ? 'Loading…' : 'This dataset has no layer to draw.'}</p>}
      <ul className="gis-layers">
        {layers.map((l) => (
          <li key={l.id} className={l.visible ? '' : 'off'}>
            <div className="gis-row">
              <input type="checkbox" checked={l.visible} onChange={(e) => setVisible(l, e.target.checked)} aria-label={`Show ${l.name}`} />
              {l.kind === 'raster'
                ? <Icon name="image" size={17} className="gis-kind" />
                : <span className="gis-swatch" style={{ background: l.color }} aria-hidden="true" />}
              <button type="button" className="gis-name" onClick={() => setOpen(open === l.id ? null : l.id)} aria-expanded={open === l.id}>
                <span>{l.name}</span>
                <span className="muted small">
                  This dataset ·{' '}
                  {l.kind === 'raster'
                    ? (l.src ? `${l.src.bands.length} band${l.src.bands.length > 1 ? 's' : ''}`
                      : `Image${l.geo?.bands?.length ? ` · ${l.geo.bands.length} band${l.geo.bands.length > 1 ? 's' : ''}` : ''}`)
                    : `${(l.count || 0).toLocaleString()} features`}
                </span>
              </button>
              <button type="button" className="icon-btn" title="Zoom to layer" aria-label={`Zoom to ${l.name}`} onClick={() => fitTo([l.id])}><Icon name="zoomin" size={17} /></button>
            </div>
            {l.kind === 'raster' && l.legend && <Legend legend={l.legend} />}
            {open === l.id && (
              <div className="gis-settings">
                <label className="gis-field">Transparency
                  <input type="range" min={0} max={100} value={Math.round((1 - l.opacity) * 100)}
                         onChange={(e) => setOpacity(l, 1 - Number(e.target.value) / 100)} />
                  <span className="small muted">{Math.round((1 - l.opacity) * 100)}%</span>
                </label>
                {l.kind === 'vector' && (
                  <>
                    <label className="gis-field">Colour <input type="color" value={l.color} onChange={(e) => setColor(l, e.target.value)} /></label>
                    {l.geomTypes && <p className="small muted">Geometry: {l.geomTypes}</p>}
                  </>
                )}
                {l.kind === 'raster' && l.src && <Symbology l={l} onChange={(p) => setStyle(l, p)} />}
                {l.kind === 'raster' && l.geo && <GeoBands l={l} onChange={(b, s) => setGeoBands(l, b, s)} />}
              </div>
            )}
          </li>
        ))}
      </ul>
    </aside>
  )
}

function Legend({ legend }: { legend: Rendered['legend'] }) {
  if (legend.kind === 'ramp') {
    return (
      <div className="gis-legend">
        <span className="gis-ramp" style={{ background: legend.colors }} />
        <span className="gis-ramp-labels small muted"><span>{num(legend.lo)}</span><span>{num(legend.hi)}</span></span>
      </div>
    )
  }
  if (legend.kind === 'rgb') {
    return (
      <div className="gis-legend small">
        {['Red', 'Green', 'Blue'].map((c, i) => <div key={c}><span className={`gis-chan ${c.toLowerCase()}`} />{c}: {legend.bands[i]}</div>)}
      </div>
    )
  }
  return (
    <ul className="gis-legend gis-classes small">
      {legend.items.slice(0, 40).map((it) => <li key={it.value}><span className="gis-swatch" style={{ background: it.color }} />{num(it.value)}</li>)}
    </ul>
  )
}

// Symbology for an image, like ArcGIS Pro: RGB composite, stretched single band, or unique values
function Symbology({ l, onChange }: { l: DataMapLayer; onChange: (p: Partial<RasterStyle>) => void }) {
  const [ramps, setRamps] = useState<Record<string, { label: string }>>({})
  useEffect(() => { loadGis().then((g) => setRamps(g.RAMPS)) }, [])
  const s = l.style, src = l.src
  const bands = src.bandNames
  const canUnique = src.stats.some((x) => x.unique)
  const bandSelect = (value: number, set: (i: number) => void, label: string) => (
    <label className="gis-field">{label}
      <select value={value} onChange={(e) => set(Number(e.target.value))}>
        {bands.map((b, i) => <option key={i} value={i}>{b}</option>)}
      </select>
    </label>
  )
  return (
    <>
      <label className="gis-field">Show as
        <select value={s.mode} onChange={(e) => onChange({ mode: e.target.value as RasterStyle['mode'] })}>
          {bands.length >= 3 && <option value="rgb">RGB composite</option>}
          <option value="single">Stretched (one band)</option>
          {canUnique && <option value="unique">Unique values (classes)</option>}
        </select>
      </label>
      {s.mode === 'rgb' && (
        <>
          {bandSelect(s.rgb[0], (i) => onChange({ rgb: [i, s.rgb[1], s.rgb[2]] }), 'Red')}
          {bandSelect(s.rgb[1], (i) => onChange({ rgb: [s.rgb[0], i, s.rgb[2]] }), 'Green')}
          {bandSelect(s.rgb[2], (i) => onChange({ rgb: [s.rgb[0], s.rgb[1], i] }), 'Blue')}
        </>
      )}
      {s.mode !== 'rgb' && bands.length > 1 && bandSelect(s.band, (i) => onChange({ band: i }), 'Band')}
      {s.mode === 'single' && (
        <label className="gis-field">Colour ramp
          <select value={s.ramp} onChange={(e) => onChange({ ramp: e.target.value })}>
            {Object.entries(ramps).map(([k, r]) => <option key={k} value={k}>{r.label}</option>)}
          </select>
        </label>
      )}
      {s.mode !== 'unique' && (
        <label className="gis-field">Stretch
          <select value={s.stretch} onChange={(e) => onChange({ stretch: e.target.value as RasterStyle['stretch'] })}>
            <option value="percent">Percent clip (2% – 98%)</option>
            <option value="minmax">Minimum – maximum</option>
          </select>
        </label>
      )}
      <label className="check-line small"><input type="checkbox" checked={s.hideZero} onChange={(e) => onChange({ hideZero: e.target.checked })} /> Hide 0 values (background)</label>
      <p className="small muted">
        Map preview {src.fullWidth.toLocaleString()} × {src.fullHeight.toLocaleString()} px · {src.crsLabel}
        {src.noData !== null ? ` · no data ${src.noData}` : ''}
      </p>
    </>
  )
}

// Bands and stretch of an image drawn by the server (as on the internal portal)
function GeoBands({ l, onChange }: { l: DataMapLayer; onChange: (bands: number[], stretch: string) => void }) {
  const g = l.geo
  if (!g.canChooseBands || !g.bands?.length) {
    return <p className="small muted">{g.note || 'This image is drawn as published; its bands cannot be chosen.'}</p>
  }
  const bands = l.bands || g.defaultBands || [1]
  const rgb = bands.length >= 3
  const pick = (value: number, set: (n: number) => void, label: string) => (
    <label className="gis-field">{label}
      <select value={value} onChange={(e) => set(Number(e.target.value))}>
        {g.bands.map((b) => <option key={b.index} value={b.index}>{b.name}</option>)}
      </select>
    </label>
  )
  return (
    <>
      {g.presets?.length > 0 && (
        <label className="gis-field">Bands
          <select value={g.presets.findIndex((p) => p.bands.join(',') === bands.join(','))}
                  onChange={(e) => { const p = g.presets[Number(e.target.value)]; if (p) onChange(p.bands, l.stretch) }}>
            <option value={-1}>Custom</option>
            {g.presets.map((p, i) => <option key={p.label} value={i}>{p.label}</option>)}
          </select>
        </label>
      )}
      {g.bands.length >= 3 && (
        <label className="gis-field">Show as
          <select value={rgb ? 'rgb' : 'single'}
                  onChange={(e) => onChange(e.target.value === 'rgb' ? (g.defaultBands?.length >= 3 ? g.defaultBands : [1, 2, 3]) : [bands[0]], l.stretch)}>
            <option value="rgb">RGB composite</option>
            <option value="single">One band (grey)</option>
          </select>
        </label>
      )}
      {rgb ? (
        <>
          {pick(bands[0], (n) => onChange([n, bands[1], bands[2]], l.stretch), 'Red')}
          {pick(bands[1], (n) => onChange([bands[0], n, bands[2]], l.stretch), 'Green')}
          {pick(bands[2], (n) => onChange([bands[0], bands[1], n], l.stretch), 'Blue')}
        </>
      ) : g.bands.length > 1 && pick(bands[0], (n) => onChange([n], l.stretch), 'Band')}
      <label className="gis-field">Stretch
        <select value={l.stretch} onChange={(e) => onChange(bands, e.target.value)}>
          <option value="percent">Percent clip</option>
          <option value="stddev">Standard deviation</option>
          <option value="minmax">Minimum – maximum</option>
          <option value="none">None</option>
        </select>
      </label>
      {g.sourceLabel && <p className="small muted">From {g.sourceLabel}</p>}
    </>
  )
}
