// Themes come from the "Theme" classification in the catalogue (Theme.Electricity ...).
// Each has an RSA-palette colour, the photo used on slides and cards, and an MDI icon name (see Icon.tsx).
const BASE = import.meta.env.BASE_URL
export const THEMES = {
  Electricity:    { label: 'Electricity',     color: '#E58A00', image: `${BASE}slides/electricity.jpg`, icon: 'flash' },
  Telecom:        { label: 'Telecom',         color: '#0F8B6E', image: `${BASE}slides/telecom.jpg`,     icon: 'tower' },
  Transport:      { label: 'Transport',       color: '#6B4FD8', image: `${BASE}slides/transport.jpg`,   icon: 'bus' },
  Water:          { label: 'Water',           color: '#009DD7', image: `${BASE}slides/water.jpg`,       icon: 'water' },
  SocialServices: { label: 'Social services', color: '#C2185B', image: `${BASE}slides/social.jpg`,      icon: 'school' },
  Boundaries:     { label: 'Boundaries',      color: '#4B5D73', image: `${BASE}slides/boundaries.jpg`,  icon: 'map' },
  // Newer themes: drop a photo in public/slides/<name>.jpg; until then the card shows the theme colour
  Mining:         { label: 'Mining',          color: '#7B5B3A', image: `${BASE}slides/mining.jpg`,      icon: 'mining' },
  Environment:    { label: 'Environment',     color: '#4E9A2E', image: `${BASE}slides/environment.jpg`, icon: 'leaf' },
  Agriculture:    { label: 'Agriculture',     color: '#9A8A12', image: `${BASE}slides/agriculture.jpg`, icon: 'plant' },
  Buildings:      { label: 'Buildings',       color: '#B4532A', image: `${BASE}slides/buildings.jpg`,   icon: 'building' },
  Imagery:        { label: 'Imagery',         color: '#2E7D4F', image: `${BASE}slides/other.jpg`,       icon: 'satellite' },
  Other:          { label: 'Other',           color: '#5C6B7A', image: `${BASE}slides/other.jpg`,       icon: 'satellite' },
}
export const themeOf = (name) => THEMES[name] || { ...THEMES.Other, label: name || 'Other' }
export const HERO_IMAGE = `${BASE}slides/hero.jpg`
