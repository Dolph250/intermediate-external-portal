import {
  mdiMagnify, mdiViewGridOutline, mdiChevronDown, mdiWeatherSunny, mdiWeatherNight, mdiLogin,
  mdiAccountCircleOutline, mdiEyeOutline, mdiDownload, mdiShareVariant, mdiTableColumn,
  mdiCalendarBlankOutline, mdiArrowRight, mdiArrowLeft, mdiLayersOutline, mdiLockOutline,
  mdiChatProcessingOutline, mdiClose, mdiSend, mdiCheck, mdiContentCopy, mdiMapMarkerOutline,
  mdiEmailOutline, mdiPhoneOutline, mdiMenu, mdiSatelliteVariant, mdiFlash, mdiRadioTower, mdiBus,
  mdiWater, mdiSchool, mdiMapOutline, mdiLinkedin, mdiFacebook, mdiWhatsapp, mdiInstagram,
  mdiYoutube, mdiDotsVertical, mdiApi, mdiInformationOutline, mdiTrendingUp,
  mdiImageOutline, mdiMagnifyPlusOutline, mdiVectorPolygon, mdiTable,
} from '@mdi/js'

// Material Design Icons (@mdi/js). Only the icons listed here end up in the build.
const X_LOGO = 'M17.75 3h3.07l-6.71 7.67L22 21h-6.18l-4.84-6.33L5.44 21H2.37l7.18-8.2L2 3h6.34l4.37 5.78L17.75 3Zm-1.08 16.17h1.7L7.4 4.74H5.58l11.09 14.43Z'

const PATHS = {
  search: mdiMagnify, grid: mdiViewGridOutline, chevron: mdiChevronDown, sun: mdiWeatherSunny,
  moon: mdiWeatherNight, login: mdiLogin, user: mdiAccountCircleOutline, eye: mdiEyeOutline,
  download: mdiDownload, share: mdiShareVariant, columns: mdiTableColumn, calendar: mdiCalendarBlankOutline,
  arrow: mdiArrowRight, back: mdiArrowLeft, layers: mdiLayersOutline, lock: mdiLockOutline,
  chat: mdiChatProcessingOutline, close: mdiClose, send: mdiSend, check: mdiCheck, copy: mdiContentCopy,
  pin: mdiMapMarkerOutline, mail: mdiEmailOutline, phone: mdiPhoneOutline, menu: mdiMenu,
  satellite: mdiSatelliteVariant, api: mdiApi, info: mdiInformationOutline, trending: mdiTrendingUp,
  dots: mdiDotsVertical,
  // map layers and downloads
  image: mdiImageOutline, zoomin: mdiMagnifyPlusOutline, vector: mdiVectorPolygon, table: mdiTable,
  // themes
  flash: mdiFlash, tower: mdiRadioTower, bus: mdiBus, water: mdiWater, school: mdiSchool, map: mdiMapOutline,
  // brands
  linkedin: mdiLinkedin, facebook: mdiFacebook, whatsapp: mdiWhatsapp, instagram: mdiInstagram,
  youtube: mdiYoutube, x: X_LOGO,
}

export default function Icon({ name, size = 18, className, title }: { name?: any; size?: any; className?: any; title?: any; children?: any }) {
  return (
    <svg className={className} viewBox="0 0 24 24" width={size} height={size} fill="currentColor"
         aria-hidden={title ? undefined : 'true'} role={title ? 'img' : undefined}>
      {title && <title>{title}</title>}
      <path d={PATHS[name] || ''} />
    </svg>
  )
}
