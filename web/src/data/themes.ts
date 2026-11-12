// Themes come from the "Theme" classification in the catalogue (Theme.Electricity ...).
// Each has the RSA blue (one colour for all), the photo used on slides and cards, and an MDI icon name (see Icon.tsx).
const BASE = import.meta.env.BASE_URL
// One colour for every sector: the RSA blue (no per-sector colours, by design)
export const RSA = '#0079A8'
export const THEMES = {
  Electricity:    { label: 'Electricity',     color: RSA, image: `${BASE}slides/electricity.jpg`, icon: 'flash' },
  Telecom:        { label: 'Telecom',         color: RSA, image: `${BASE}slides/telecom.jpg`,     icon: 'tower' },
  Transport:      { label: 'Transport',       color: RSA, image: `${BASE}slides/transport.jpg`,   icon: 'bus' },
  Water:          { label: 'Water',           color: RSA, image: `${BASE}slides/water.jpg`,       icon: 'water' },
  SocialServices: { label: 'Social services', color: RSA, image: `${BASE}slides/socialservices.jpg`,      icon: 'school' },
  Boundaries:     { label: 'Boundaries',      color: RSA, image: `${BASE}slides/boundaries.jpg`,  icon: 'map' },
  Mining:         { label: 'Mining',          color: RSA, image: `${BASE}slides/mining.jpg`,      icon: 'mining' },
  Disaster:       { label: 'Disaster',        color: RSA, image: `${BASE}slides/disaster.jpg`,    icon: 'fire' },
  Population:     { label: 'Population',      color: RSA, image: `${BASE}slides/population.jpg`,  icon: 'people' },
  Economy:        { label: 'Economy',         color: RSA, image: `${BASE}slides/economy.jpg`,     icon: 'factory' },
  LandUse:        { label: 'Land use',        color: RSA, image: `${BASE}slides/landuse.jpg`,     icon: 'zoning' },
  Environment:    { label: 'Environment',     color: RSA, image: `${BASE}slides/environment.jpg`, icon: 'tree' },
  Agriculture:    { label: 'Agriculture',     color: RSA, image: `${BASE}slides/agriculture.jpg`, icon: 'tractor' },
  Buildings:      { label: 'Buildings',       color: RSA, image: `${BASE}slides/buildings.jpg`,   icon: 'building' },
  Imagery:        { label: 'Imagery',         color: RSA, image: `${BASE}slides/imagery.jpg`,       icon: 'satellite' },
  Other:          { label: 'Other',           color: RSA, image: `${BASE}slides/other.jpg`,       icon: 'satellite' },
}
// Catalogue tag names however they are spelled (Theme.boundary, Theme.Social_Services, Theme.Minerals ...)
// mapped onto the keys above, so a dataset never falls into "Other" because of a spelling.
const ALIASES: Record<string, keyof typeof THEMES> = {
  electricity: 'Electricity', energy: 'Electricity', power: 'Electricity',
  telecom: 'Telecom', telecoms: 'Telecom', telecommunication: 'Telecom', telecommunications: 'Telecom', ict: 'Telecom',
  transport: 'Transport', transportation: 'Transport', roads: 'Transport', mobility: 'Transport',
  water: 'Water', watersanitation: 'Water', wash: 'Water',
  socialservices: 'SocialServices', social: 'SocialServices', services: 'SocialServices', health: 'SocialServices', education: 'SocialServices',
  boundaries: 'Boundaries', boundary: 'Boundaries', admin: 'Boundaries', administrative: 'Boundaries', administrativeboundaries: 'Boundaries',
  mining: 'Mining', mines: 'Mining', minerals: 'Mining', quarry: 'Mining',
  disaster: 'Disaster', disasters: 'Disaster', hazard: 'Disaster', hazards: 'Disaster', emergency: 'Disaster', risk: 'Disaster',
  population: 'Population', demography: 'Population', demographics: 'Population', census: 'Population', people: 'Population',
  economy: 'Economy', economic: 'Economy', trade: 'Economy', industry: 'Economy', tourism: 'Economy', business: 'Economy',
  landuse: 'LandUse', land: 'LandUse', landuseplanning: 'LandUse', planning: 'LandUse', zoning: 'LandUse', cadastre: 'LandUse',
  environment: 'Environment', environmental: 'Environment', forest: 'Environment', forestry: 'Environment', climate: 'Environment',
  agriculture: 'Agriculture', agricultural: 'Agriculture', farming: 'Agriculture', crops: 'Agriculture',
  buildings: 'Buildings', building: 'Buildings', housing: 'Buildings', settlements: 'Buildings', urban: 'Buildings',
  imagery: 'Imagery', image: 'Imagery', images: 'Imagery', satellite: 'Imagery', earthobservation: 'Imagery',
  other: 'Other', '': 'Other',
}
/** The THEMES key for a catalogue theme name; a theme not listed above keeps its own name. */
export const themeKey = (name?: string) => ALIASES[String(name || '').toLowerCase().replace(/[^a-z]/g, '')] || name || 'Other'
export const themeOf = (name?: string) => THEMES[themeKey(name)] || { ...THEMES.Other, label: String(name || 'Other').replace(/[_-]+/g, ' ') }
export const HERO_IMAGE = `${BASE}slides/hero.jpg`
