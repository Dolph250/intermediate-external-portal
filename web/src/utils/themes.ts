// Look up a dataset's theme (label, colour, photo, icon) from however the catalogue spells it.
import { THEMES, THEME_ALIASES } from '../constants/themes'

/** The THEMES key for a catalogue theme name; a theme not listed above keeps its own name (see THEME_ALIASES). */
export const themeKey = (name?: string) => THEME_ALIASES[String(name || '').toLowerCase().replace(/[^a-z]/g, '')] || name || 'Other'
export const themeOf = (name?: string) => THEMES[themeKey(name)] || { ...THEMES.Other, label: String(name || 'Other').replace(/[_-]+/g, ' ') }
