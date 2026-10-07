import DatasetBrowser from '../components/DatasetBrowser'

export default function DatasetsPage() {
  return (
    <div className="container page">
      <div className="page-head">
        <h1>Datasets</h1>
        <p className="muted">Browse geospatial datasets catalogued by the Rwanda Space Agency.</p>
      </div>
      <DatasetBrowser />
    </div>
  )
}
