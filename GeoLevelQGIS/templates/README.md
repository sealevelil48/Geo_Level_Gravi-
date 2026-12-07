# Planning template (stub)

Put the agreed stub GeoPackage here as **`plan_template.gpkg`**.

When it exists and holds both layers below, **Project → New Project** copies
it as the new project's GeoPackage (`<project>.gpkg`) instead of
creating the default empty schema:

| Layer         | Geometry                  |
|---------------|---------------------------|
| `plan_points` | Point / MultiPoint        |
| `plan_lines`  | LineString / MultiLineString |

Its fields (and any base features it contains) become the starting point of
the plan. A file without both layers is ignored. The default schema is in
`geo_level_plan.py` (`POINT_FIELDS`, `LINE_FIELDS`).
