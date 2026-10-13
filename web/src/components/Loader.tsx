export default function Loader({ text = 'Loading…' }: { text?: any; children?: any }) {
  return <div className="loader" role="status"><span className="spin" />{text}</div>
}
