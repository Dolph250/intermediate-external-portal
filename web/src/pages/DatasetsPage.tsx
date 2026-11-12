import DatasetBrowser from '../components/DatasetBrowser'
import RequestDataButton from '../components/RequestData'
import Icon from '../components/Icon'

// The catalogue: every published dataset, with search, sector filter, sorting and grid / list views.
export default function DatasetsPage() {
  return (
    <div className="container page">
      <div className="page-head cat-head">
        <div>
          <p className="lux-eyebrow">Data catalogue</p>
          <h1>Explore the datasets</h1>
          <p className="muted">Published geospatial datasets from the Rwanda Space Agency and partner institutions.
            Not finding what you need? It may not be published yet: you can request it.</p>
        </div>
        <RequestDataButton className="btn btn-outline" openKey="catalogue"><Icon name="send" size={16} /> Request a dataset</RequestDataButton>
      </div>
      <DatasetBrowser />
    </div>
  )
}
