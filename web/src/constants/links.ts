// Fixed outside addresses used by the portal. The portal's own services are in config/services.ts.

/** An Esri basemap tile URL template for Leaflet (service e.g. 'World_Imagery'). */
export const esriTiles = (service: string): string =>
  `https://server.arcgisonline.com/ArcGIS/rest/services/${service}/MapServer/tile/{z}/{y}/{x}`

/** Rwanda Space Agency's social media pages (footer). */
export const RSA_SOCIAL = {
  x: 'https://x.com/RwandaSpace',
  instagram: 'https://www.instagram.com/rwandaspaceagency',
  youtube: 'https://www.youtube.com/@rwandaspaceagency',
  linkedin: 'https://www.linkedin.com/company/rwanda-space-agency',
} as const

/** "Share this dataset" links for a page URL and a short text. */
export const shareLinks = (url: string, text: string) => ({
  linkedin: `https://www.linkedin.com/sharing/share-offsite/?url=${encodeURIComponent(url)}`,
  x: `https://twitter.com/intent/tweet?url=${encodeURIComponent(url)}&text=${encodeURIComponent(text)}`,
  facebook: `https://www.facebook.com/sharer/sharer.php?u=${encodeURIComponent(url)}`,
  whatsapp: `https://wa.me/?text=${encodeURIComponent(`${text} ${url}`)}`,
  email: `mailto:?subject=${encodeURIComponent(text)}&body=${encodeURIComponent(url)}`,
})
