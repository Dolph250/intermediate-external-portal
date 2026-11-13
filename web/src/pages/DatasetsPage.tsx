import DatasetBrowser from '../components/DatasetBrowser'
import RequestDataButton from '../components/RequestData'
import Icon from '../components/Icon'

const BANNER = `${import.meta.env.BASE_URL}slides/hero.jpg`

// The catalogue: a banner (the RSA teleport photo, as on the About page), then every published dataset with
// search, sector filter, sorting and grid / list views.
export default function DatasetsPage() {
  return (
    <div className="container page cat-page">
      <section className="cat-banner" style={{ ['--banner' as any]: `url("${BANNER}")` }}>
        <div className="cat-banner-text">
          <h1>Discover Rwanda's geospatial data</h1>
          <p>Explore, visualise and access authoritative datasets from the Rwanda Space Agency and partner institutions.</p>
          <RequestDataButton className="cat-banner-link" openKey="catalogue">
            <Icon name="send" size={15} /> Not published yet? Request a dataset</RequestDataButton>
        </div>
      </section>
      <DatasetBrowser pageSize={9} />
    </div>
  )
}
