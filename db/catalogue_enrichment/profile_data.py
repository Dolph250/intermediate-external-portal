"""
profile_data.py - first fill of the GeoHub metadata profile for the 33 gisdb tables.

Everything here comes from what is already in the catalogue (descriptions, owners,
tags, the schema export) or from the column definitions. Values that are an
educated guess end in "[confirm]": the generator leaves them OUT of the published
description until a Data Steward checks them and deletes the marker.
Blank = unknown; that line is simply not shown.
"""
C = " [confirm]"
WGS84 = "EPSG:4326 (WGS 84)"
DIST_UNITS = ("Distances are straight-line (Euclidean, not along roads) and in metres (m); "
              "coordinates are decimal degrees (WGS 84).")
DB = "Database table"

# fields shared by every row unless overridden
DEFAULTS = {
    "crs": WGS84,
    "fileFormat": DB,
    "updateFrequency": "Irregular / one-off" + C,
    "datasetVersion": "1.0",
}

HOUSES_METHOD = ("Building outlines extracted from imagery (the confidence column holds the detection "
                 "certainty), then enriched in PostGIS: each building received the administrative "
                 "hierarchy by spatial overlay and the straight-line distance to the nearest bus stop, "
                 "school, health facility, water point, LV line, MV line, telecom tower and fibre cable, "
                 "with a distance class for each.")
HOUSES_REGIONAL = ("Regional split of the national houses layer, made for query performance; "
                   "identical schema and the same processing.")
VILLAGES_METHOD = ("Village boundary polygons joined in PostGIS with the building, school, health, "
                   "bus stop, water, tower and network layers: counts of assets inside each village, "
                   "total network lengths, average distances to each service and derived access classes.")

PROFILES = {
  # ------------------------------------------------------------- telecom
  "towers_rw": dict(
    lead="Telecommunications tower locations across Rwanda; one row is one tower.",
    featureType="Telecom towers", theme="Telecom", geometryType="Point",
    adminLevel="National", region="Multiple provinces / national",
    dataProvider="Rwanda Utilities Regulatory Authority (RURA)", productType="Source",
    methodology="Tower point locations as supplied by the data provider. Used in GeoHub as the source layer "
                "for the tower_distance attributes in the houses_* and villages_* tables.",
    units="Coordinates are decimal degrees (WGS 84).",
    accessLevel="Confidential" + C,
    usage="Telecom coverage and siting analysis; distance-to-tower indicators for buildings and villages."),
  "new_towers": dict(
    lead="Updated or planned telecom tower locations.",
    featureType="Telecom towers (updated or planned)", theme="Telecom", geometryType="Point",
    dataProvider="Rwanda Utilities Regulatory Authority (RURA)", productType="Source",
    qualityNotes="The vintage of this layer and its relationship to towers_rw are not documented; confirm "
                 "both before combining the two layers.",
    accessLevel="Confidential" + C),
  "tower": dict(
    lead="Telecom tower point layer kept as a working or earlier version alongside towers_rw and new_towers.",
    featureType="Telecom towers (working copy)", theme="Telecom", geometryType="Point",
    productType="Intermediate", dataProvider="Rwanda Utilities Regulatory Authority (RURA)" + C,
    qualityNotes="Not the authoritative tower layer; confirm which of tower, towers_rw and new_towers is "
                 "authoritative before any analysis.",
    accessLevel="Internal"),
  "fiber_rw": dict(
    lead="Fibre optic cable routes across Rwanda.",
    featureType="Fibre optic cable routes", theme="Telecom", geometryType="Line",
    adminLevel="National", region="Multiple provinces / national",
    dataProvider="Rwanda Utilities Regulatory Authority (RURA)", productType="Source",
    methodology="Cable routes converted from the provider's KML export. Used in GeoHub as the source layer "
                "for the fiber_distance attributes in other tables.",
    qualityNotes="Several columns (symbolid, altmode, base, clamped, extruded, snippet, popupinfo) are KML "
                 "rendering artefacts from the original export and carry no analytical meaning.",
    units="Coordinates are decimal degrees (WGS 84); lengths computed from this layer are in metres.",
    accessLevel="Confidential" + C,
    usage="Connectivity planning; distance-to-fibre indicators for buildings and villages."),
  # ------------------------------------------------------------- electricity
  "power_lv_rw": dict(
    lead="Low-voltage (LV) electricity distribution lines for Rwanda: the part of the network that reaches end users.",
    featureType="Low-voltage distribution lines", theme="Electricity", geometryType="Line",
    adminLevel="National", region="Multiple provinces / national",
    dataProvider="Rwanda Energy Group (REG)", productType="Source",
    methodology="Line network as supplied by the data provider. Used in GeoHub as the source layer for the "
                "lv_distance and len_lv attributes in other tables.",
    units="Coordinates are decimal degrees (WGS 84); lengths computed from this layer are in metres.",
    accessLevel="Confidential" + C,
    usage="Electrification planning and access-to-electricity indicators."),
  "power_mv_rw": dict(
    lead="Medium-voltage (MV) electricity lines for Rwanda, which feed the transformers that supply the LV network.",
    featureType="Medium-voltage lines", theme="Electricity", geometryType="Line",
    adminLevel="National", region="Multiple provinces / national",
    dataProvider="Rwanda Energy Group (REG)", productType="Source",
    methodology="Line network as supplied by the data provider. Used in GeoHub as the source layer for the "
                "mv_distance and len_mv attributes in other tables.",
    units="Coordinates are decimal degrees (WGS 84); lengths computed from this layer are in metres.",
    accessLevel="Confidential" + C,
    usage="Grid extension planning and access-to-electricity indicators."),
  # ------------------------------------------------------------- water
  "water_rw": dict(
    lead="Point locations of 240 water supply sources across Rwanda, compiled from a water source register "
         "attributed to the Water and Sanitation Corporation (WASAC).",
    featureType="Water supply sources (springs, boreholes, river and lake intakes, dams)", theme="Water",
    geometryType="Point", adminLevel="National", region="Multiple provinces / national",
    boundingBox="28.91, -2.66, 30.55, -1.32",
    dataProvider="Water and Sanitation Corporation (WASAC)", productType="Source",
    updateFrequency="Irregular / one-off",
    methodology="GPS field survey of water sources; the survey period is not recorded in the source. "
                "Catalogued in GeoHub in October 2026 as a one-off release. Reference layer for the "
                "distance-to-water values in the houses and villages tables.",
    qualityNotes="Discharge is missing for 71 sources and capacity for 164; their units are not recorded and "
                 "appear to differ between survey batches, so do not compare or aggregate them across regions "
                 "until the units are confirmed. Positional accuracy is not documented. The far east of the "
                 "country is not covered. The source code is complete and unique and is a reliable join key.",
    units="Altitude in metres above sea level; coordinates in decimal degrees (WGS 84); discharge and "
          "capacity units are not recorded.",
    accessLevel="Public" + C,
    usage="Mapping water supply infrastructure, access-to-water analysis and planning of water services."),
  # ------------------------------------------------------------- social services
  "health_rw": dict(
    lead="National health facility point layer, 640 facilities, with infrastructure proximity attributes.",
    featureType="Health facilities", theme="Social services", geometryType="Point",
    adminLevel="National", region="Multiple provinces / national",
    dataProvider="Ministry of Health (MINISANTE)" + C, productType="Source",
    methodology="Facility locations from the provider, enriched in PostGIS with straight-line distances to "
                "the power, fibre and tower layers. Source layer for the health_distance values in the "
                "houses_* and villages_* tables.",
    qualityNotes="All rows have a non-null, unique ogc_fid and a non-null geometry. health_info is a much "
                 "smaller extract (155 facilities), not a superset.",
    units=DIST_UNITS, accessLevel="Public" + C,
    usage="Access-to-health analysis and service planning."),
  "health_info": dict(
    lead="Health facility register with GPS coordinates, facility type and distances to infrastructure; "
         "a 155-facility subset, not the national register.",
    featureType="Health facilities (subset)", theme="Social services", geometryType="Point",
    dataProvider="Ministry of Health (MINISANTE)" + C, productType="Derived",
    methodology="Facility register with straight-line distances to LV power, MV power, fibre and telecom "
                "towers computed in PostGIS, each with a distance class.",
    qualityNotes="Only 155 facilities - use health_rw (640) for national coverage. Column names carry unit "
                 "suffixes such as lv_dist(m) and are truncated by the shapefile 10-character limit.",
    units=DIST_UNITS, accessLevel="Internal"),
  "schools_rw": dict(
    lead="National school point layer, 4,197 schools, with infrastructure proximity attributes.",
    featureType="Schools", theme="Social services", geometryType="Point",
    adminLevel="National", region="Multiple provinces / national",
    dataProvider="Ministry of Education (MINEDUC)" + C, productType="Source",
    methodology="School locations from the provider, enriched in PostGIS with straight-line distances to "
                "infrastructure. Source layer for the school_distance columns in the houses_* and "
                "villages_* tables.",
    qualityNotes="All rows have a non-null, unique ogc_fid and a non-null geometry. school_info holds only "
                 "403 rows - a different, much smaller extract, not a superset.",
    units=DIST_UNITS, accessLevel="Public" + C,
    usage="Access-to-education analysis and school planning."),
  "school_info": dict(
    lead="School locations with administrative hierarchy and infrastructure access metrics; a 403-school "
         "subset, not national coverage.",
    featureType="Schools (subset)", theme="Social services", geometryType="Point",
    dataProvider="Ministry of Education (MINEDUC)" + C, productType="Derived",
    qualityNotes="Only 403 schools; schools_rw holds 4,197. Reconcile the two before using either for counts.",
    units=DIST_UNITS, accessLevel="Internal"),
  # ------------------------------------------------------------- transport
  "bus_stops_rw": dict(
    lead="719 bus stop locations enriched with straight-line distances to telecom and power infrastructure "
         "(fibre, LV, MV, towers) and matching distance classes.",
    featureType="Bus stops", theme="Transport", geometryType="Point",
    dataProvider="Rwanda Utilities Regulatory Authority (RURA)", productType="Derived",
    methodology="Stop locations from the provider, enriched in PostGIS with straight-line distances to the "
                "fibre, LV, MV and tower layers and a distance class for each.",
    qualityNotes="719 stops - a larger set than bus_info (462), so the two layers are not interchangeable; "
                 "reconcile them before treating either as complete.",
    units=DIST_UNITS, accessLevel="Public" + C,
    usage="Public transport accessibility and infrastructure co-location analysis."),
  "bus_info": dict(
    lead="Public transport stop locations in the City of Kigali with the full administrative hierarchy "
         "(province to village); 462 stops.",
    featureType="Bus stops", theme="Transport", geometryType="Point",
    adminLevel="Province", region="Kigali City",
    dataProvider="Rwanda Utilities Regulatory Authority (RURA)", productType="Derived",
    methodology="Stop locations from the provider with the administrative hierarchy assigned by spatial "
                "overlay in PostGIS.",
    qualityNotes="Verified scope: City of Kigali only - one province and 3 districts, despite the generic "
                 "table name. All 462 rows have non-null gid, globalid, name, district and geometry; "
                 "globalid is unique. For wider coverage use bus_stops_rw (719 stops).",
    units="Coordinates are decimal degrees (WGS 84).", accessLevel="Public" + C),
  # ------------------------------------------------------------- boundaries and land
  "sectors": dict(
    lead="Rwanda sector boundaries (ADM3), the level below district and above cell: 416 sectors, complete "
         "national coverage matching the official count.",
    featureType="Administrative sectors", theme="Boundaries", geometryType="Polygon",
    adminLevel="Sector", region="Multiple provinces / national",
    dataProvider="National Institute of Statistics of Rwanda (NISR)" + C, productType="Reference",
    qualityNotes="Use the numeric codes (prov_id, dist_id, sect_id) rather than names when joining, as name "
                 "spellings vary between sources. The geometry column is named geometry.",
    units="Coordinates are decimal degrees (WGS 84).", accessLevel="Public" + C,
    usage="The reference layer for all sector-level aggregation and reporting."),
  "kgl_parcels": dict(
    lead="Cadastral land parcel boundaries for the City of Kigali: 448,893 parcels in Gasabo, Kicukiro and "
         "Nyarugenge.",
    featureType="Land parcels (cadastre)", theme="Land cover and land use", geometryType="Polygon",
    adminLevel="Province", region="Kigali City",
    dataProvider="National Land Authority (NLA)" + C, productType="Reference",
    qualityNotes="Measured 2026-09-09: 9 UPI values are duplicated across 16 rows (UPI 1/03/08/01/1677 "
                 "appears 4 times), so UPI is NOT reliably unique and a join on it will fan out. 82 parcels "
                 "have no geometry, mostly in Kicukiro (Gahanga 30, Kanombe 12, Nyarugunga 8, Masaka 6) and "
                 "Gasabo (Rusororo 14); filter with WHERE geom IS NOT NULL for spatial work. UPI is the land "
                 "registry's parcel identifier and the join key to registry records; gid is a surrogate key.",
    units="Coordinates are decimal degrees (WGS 84); compute areas with ST_Area(geom::geography) for m².",
    accessLevel="Restricted" + C),
  "masterplan": dict(
    lead="City of Kigali Master Plan zoning: 5,856 zones with a three-level classification (level1 to level3) "
         "and a zoning name.",
    featureType="Land-use zoning", theme="Land cover and land use", geometryType="Polygon",
    adminLevel="Province", region="Kigali City",
    dataProvider="City of Kigali" + C, productType="Reference",
    qualityNotes="All rows have a non-null gid, zoning name and geometry. The geometry carries Z and M "
                 "values (MultiPolygonZM). shape_leng, shape_le_1, shape_area and area_sqkm come from the "
                 "source export - for reliable areas use ST_Area(geom::geography).",
    units="area_sqkm in square kilometres; coordinates in decimal degrees (WGS 84).",
    accessLevel="Public" + C, usage="Urban planning, permitting and land-use analysis."),
  "locations": dict(
    lead="General-purpose layer of named locations across Rwanda that mixes several location classes.",
    featureType="Named locations", theme="Boundaries" + C, geometryType="Polygon",
    productType="Reference" + C,
    qualityNotes="Check the type or category columns before filtering, as the layer mixes several classes. "
                 "The geometry is stored as MultiPolygonZM although the layer is described as points of "
                 "interest - confirm what each feature represents.",
    accessLevel="Internal"),
  # ------------------------------------------------------------- buildings (EO-derived)
  "houses": dict(
    lead="National building footprint layer; each row is one building, with distances to the nearest "
         "services and infrastructure and its administrative hierarchy.",
    featureType="Buildings", theme="Land cover and land use", geometryType="Polygon",
    adminLevel="National", region="Multiple provinces / national",
    dataProvider="Rwanda Space Agency (RSA)" + C, productType="Derived",
    methodology=HOUSES_METHOD,
    qualityNotes="The confidence column reflects detection certainty from the imagery-based extraction. "
                 "Regional subsets exist (houses_east/north/south/west/kgl) for query performance; this is the "
                 "combined layer. Source imagery, extraction model and accuracy are not yet documented.",
    units=DIST_UNITS, accessLevel="Internal" + C,
    usage="Settlement mapping, service accessibility and infrastructure planning."),
  "houses_wetland": dict(
    lead="Buildings whose footprints intersect designated wetland zones.",
    featureType="Buildings in wetlands", theme="Environment and climate", geometryType="Point",
    dataProvider="Rwanda Space Agency (RSA)" + C, productType="Analytical",
    methodology="Spatial intersection of the buildings layer with wetland boundaries.",
    qualityNotes="Stored as points (one per building) although derived from footprints. Directly relevant to "
                 "flood risk and settlement regularisation - buildings here may be subject to relocation policy.",
    accessLevel="Confidential" + C),
  "houses_mini": dict(
    lead="Reduced sample of the buildings layer, most likely made for testing or faster rendering.",
    featureType="Buildings (sample)", theme="Land cover and land use", geometryType="Point",
    productType="Intermediate",
    qualityNotes="Not a complete layer - do not use for counts or coverage statistics.",
    accessLevel="Internal"),
  # ------------------------------------------------------------- villages (analytical)
  "village_complete": dict(
    lead="Village boundaries with aggregated infrastructure statistics: 1,473 villages with counts of "
         "buildings, schools, health facilities, bus stops, water points and towers, network lengths and "
         "access classes.",
    featureType="Villages with infrastructure indicators", theme="Boundaries", geometryType="Polygon",
    adminLevel="Village", dataProvider="Rwanda Space Agency (RSA)" + C, productType="Analytical",
    methodology=VILLAGES_METHOD + " This is the village-level aggregation of the building-level metrics "
                "in the houses tables.",
    qualityNotes="Verified scope: 9 districts only - not national despite the name. The row count equals "
                 "villages_kgl, so the two are most likely the same extract; confirm which is authoritative.",
    units="Counts are numbers of features; lengths in metres; average distances in metres (straight-line).",
    accessLevel="Internal" + C,
    usage="Village-level access indicators for planning and reporting."),
  "villages_kgl": dict(
    lead="Village boundaries with aggregated infrastructure statistics; 1,473 villages.",
    featureType="Villages with infrastructure indicators", theme="Boundaries", geometryType="Polygon",
    adminLevel="Village", dataProvider="Rwanda Space Agency (RSA)" + C, productType="Analytical",
    methodology=VILLAGES_METHOD,
    qualityNotes="Same row count as village_complete, so the two tables are probably duplicates of one "
                 "extract; verify before using either for counts.",
    units="Counts are numbers of features; lengths and average distances in metres.", accessLevel="Internal" + C),
  # ------------------------------------------------------------- working outputs
  "buffer": dict(
    lead="Buffer polygons from a proximity analysis, most likely service-area rings around telecom towers.",
    featureType="Buffer zones", theme="Telecom" + C, geometryType="Polygon", productType="Intermediate",
    methodology="Created with ST_Buffer during proximity analysis; retains tower and district attributes.",
    qualityNotes="Working output, not an authoritative layer - prefer the source point layers and recompute "
                 "buffers with ST_Buffer when the radius matters.",
    accessLevel="Internal"),
  "difference": dict(
    lead="Output of a geometric difference (erase) operation; surrogate identifiers and geometry only.",
    featureType="Geometry difference output", geometryType="Polygon", productType="Intermediate",
    qualityNotes="Working artefact with no attributes of its own; not intended for analysis or publication.",
    accessLevel="Internal"),
}

# regional splits share their parent's profile
for reg, region, place in [("east", "Eastern Province", "eastern Rwanda"), ("north", "Northern Province", "northern Rwanda"),
                           ("south", "Southern Province", "southern Rwanda"), ("west", "Western Province", "western Rwanda"),
                           ("kgl", "Kigali City", "the City of Kigali")]:
    PROFILES[f"houses_{reg}"] = dict(
        lead=f"Building footprints for {place} with distances to the nearest services and infrastructure; "
             f"each row is one building.",
        featureType="Buildings", theme="Land cover and land use", geometryType="Polygon",
        adminLevel="Province", region=region, dataProvider="Rwanda Space Agency (RSA)" + C,
        productType="Derived", methodology=HOUSES_METHOD + " " + HOUSES_REGIONAL,
        qualityNotes="Identical schema to houses." + (" Highest building density of the regional subsets."
                                                      if reg == "kgl" else ""),
        units=DIST_UNITS, accessLevel="Internal" + C)
    if reg != "kgl":
        PROFILES[f"villages_{reg}"] = dict(
            lead=f"Village boundaries for {place} with aggregated infrastructure statistics.",
            featureType="Villages with infrastructure indicators", theme="Boundaries", geometryType="Polygon",
            adminLevel="Village", region=region, dataProvider="Rwanda Space Agency (RSA)" + C,
            productType="Analytical", methodology=VILLAGES_METHOD + " Regional split of village_complete; "
            "identical schema.", units="Counts are numbers of features; lengths and average distances in metres.",
            accessLevel="Internal" + C)

FIELDS = [  # (custom property / key, label in the workbook)
    ("lead", "Summary (first paragraph)"), ("featureType", "Feature type"), ("theme", "Theme"),
    ("dataProvider", "Data provider"), ("dataContact", "Data contact (name, email)"),
    ("productType", "Product type"), ("geometryType", "Geometry type"), ("crs", "Coordinate reference system"),
    ("spatialResolution", "Spatial resolution or scale"), ("adminLevel", "Administrative level"),
    ("region", "Region"), ("boundingBox", "Bounding box (W, S, E, N)"),
    ("temporalStart", "Temporal start (YYYY-MM-DD)"), ("temporalEnd", "Temporal end (YYYY-MM-DD)"),
    ("updateFrequency", "Frequency"), ("fileFormat", "File format"), ("datasetVersion", "Version"),
    ("methodology", "Methodology / how it was produced"), ("qualityNotes", "Data quality notes"),
    ("units", "Units"), ("usage", "Typical uses"), ("accessLevel", "Access level (RSA_Access)"),
]
