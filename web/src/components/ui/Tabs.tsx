import type { TabItem } from '../../types/ui'

// A row of tabs. items: [key, label] pairs or plain labels; the active one is underlined.
//   <Tabs items={[['overview', 'Overview'], ['data', 'Get the data']]} active={tab} onChange={setTab} />
//   <Tabs items={['Python', 'R']} active={lang} onChange={setLang} small />
export interface TabsProps {
  items: readonly TabItem[]
  active: string
  onChange: (key: string) => void
  small?: boolean
}

export default function Tabs({ items, active, onChange, small = false }: TabsProps) {
  return (
    <div className={small ? 'tabs small' : 'tabs'}>
      {items.map((it) => {
        const [key, label] = typeof it === 'string' ? [it, it] : it
        return <button key={key} className={key === active ? 'active' : ''} onClick={() => onChange(key)}>{label}</button>
      })}
    </div>
  )
}
