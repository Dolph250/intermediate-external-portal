import {
  Search01Icon, GridViewIcon, ArrowDown01Icon, Sun03Icon, Moon02Icon, Login03Icon, UserCircleIcon,
  ViewIcon, Download04Icon, Share08Icon, LayoutThreeColumnIcon, Calendar03Icon, ArrowRight02Icon,
  ArrowLeft02Icon, Layers01Icon, LockIcon, BubbleChatIcon, Cancel01Icon, SentIcon, Tick02Icon,
  Copy01Icon, Location01Icon, Mail01Icon, Call02Icon, Menu01Icon, Satellite03Icon, ApiIcon,
  InformationCircleIcon, ChartIncreaseIcon, MoreVerticalIcon, Image01Icon, ZoomInAreaIcon, PolygonIcon,
  Table01Icon, FlashIcon, Wifi01Icon, Bus01Icon, DropletIcon, School01Icon, MapsIcon, Linkedin01Icon,
  Facebook01Icon, WhatsappIcon, InstagramIcon, YoutubeIcon, NewTwitterIcon, Mining01Icon, Leaf01Icon,
  Plant01Icon, Building03Icon, ListViewIcon, Fire02Icon, UserGroupIcon, Factory01Icon, Tree06Icon, TractorIcon, DashboardSquare01Icon,
  Home01Icon, Key01Icon, PencilEdit02Icon, Database01Icon, FileLockedIcon, Compass01Icon, UserAdd01Icon, Building02Icon,
} from '@hugeicons/core-free-icons'

// Hugeicons (https://hugeicons.com, free stroke-rounded set). Only the icons listed here end up
// in the build. Add one: import its *Icon name above and give it a key below.
type Glyph = readonly (readonly [string, Record<string, any>])[]

const ICONS: Record<string, Glyph> = {
  search: Search01Icon, grid: GridViewIcon, chevron: ArrowDown01Icon, sun: Sun03Icon, moon: Moon02Icon,
  login: Login03Icon, user: UserCircleIcon, eye: ViewIcon, download: Download04Icon, share: Share08Icon,
  columns: LayoutThreeColumnIcon, calendar: Calendar03Icon, arrow: ArrowRight02Icon, back: ArrowLeft02Icon,
  layers: Layers01Icon, lock: LockIcon, chat: BubbleChatIcon, close: Cancel01Icon, send: SentIcon,
  check: Tick02Icon, copy: Copy01Icon, pin: Location01Icon, mail: Mail01Icon, phone: Call02Icon,
  menu: Menu01Icon, satellite: Satellite03Icon, api: ApiIcon, info: InformationCircleIcon,
  trending: ChartIncreaseIcon, dots: MoreVerticalIcon, list: ListViewIcon,
  home: Home01Icon, key: Key01Icon, edit: PencilEdit02Icon, database: Database01Icon, filelock: FileLockedIcon, compass: Compass01Icon,
  useradd: UserAdd01Icon, institution: Building02Icon,
  // map layers and downloads
  image: Image01Icon, zoomin: ZoomInAreaIcon, vector: PolygonIcon, table: Table01Icon,
  // themes
  flash: FlashIcon, tower: Wifi01Icon, bus: Bus01Icon, water: DropletIcon, school: School01Icon, map: MapsIcon,
  mining: Mining01Icon, leaf: Leaf01Icon, plant: Plant01Icon, building: Building03Icon,
  fire: Fire02Icon, people: UserGroupIcon, factory: Factory01Icon, tree: Tree06Icon, tractor: TractorIcon,
  zoning: DashboardSquare01Icon,
  // brands
  linkedin: Linkedin01Icon, facebook: Facebook01Icon, whatsapp: WhatsappIcon, instagram: InstagramIcon,
  youtube: YoutubeIcon, x: NewTwitterIcon,
}

export default function Icon({ name, size = 18, className, title, weight }: {
  name?: any; size?: any; className?: any; title?: any; weight?: any; children?: any
}) {
  const glyph = ICONS[name]
  if (!glyph) return null
  return (
    <svg className={className ? `hgi ${className}` : 'hgi'} viewBox="0 0 24 24" width={size} height={size} fill="none"
         aria-hidden={title ? undefined : 'true'} role={title ? 'img' : undefined}>
      {title && <title>{title}</title>}
      {glyph.map(([tag, attrs], i) => {
        const Tag = tag as any
        return <Tag {...attrs} key={i} {...(weight && attrs.strokeWidth ? { strokeWidth: weight } : null)} />
      })}
    </svg>
  )
}
