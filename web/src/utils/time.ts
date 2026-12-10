// Every date and time the portal shows is Rwanda time (CAT, UTC+2, no daylight saving),
// whatever time zone the viewer's computer is set to.
export const RWANDA_TZ = 'Africa/Kigali'

// Options for toLocaleString / toLocaleDateString / toLocaleTimeString:
//   new Date(ms).toLocaleString(undefined, inRwanda())
//   new Date(ms).toLocaleDateString(undefined, inRwanda({ day: 'numeric', month: 'short' }))
export const inRwanda = (o: Intl.DateTimeFormatOptions = {}): Intl.DateTimeFormatOptions => ({ ...o, timeZone: RWANDA_TZ })

const STAMP = new Intl.DateTimeFormat('en-GB', {
  timeZone: RWANDA_TZ, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})

// '2026-12-10' (withTime false) or '2026-12-10 09:26' in Rwanda time
export function rwandaStamp(when: Date | number | string, withTime = true): string {
  const p = Object.fromEntries(STAMP.formatToParts(new Date(when)).map(x => [x.type, x.value]))
  const day = `${p.year}-${p.month}-${p.day}`
  return withTime ? `${day} ${p.hour}:${p.minute}` : day
}
