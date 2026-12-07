"""
geo_level_plan.py
Planning GeoPackage of a Geo Level project (תכנון).

When a project is created through "New Project" the plugin writes the
project GeoPackage ``<project folder>/<project name>.gpkg`` holding two
empty, editable spatial layers in EPSG:2039 (Israel 1993 / Israeli TM Grid):

    plan_points   Point layer       -> "נקודות תכנון" (Planning Points)
    plan_lines    LineString layer  -> "קווי תכנון"   (Planning Lines)
    project_info  attribute table   key/value project details (name, survey
                                    dates, class, method, created time)

The planner (Marina) draws the planned network into these layers in QGIS.
The execution results (geo_lines / geo_points / lv_*) are written into the
same file later; each save replaces only those tables, so the planning
layers are never changed by the execution (geo_level_gpkg._write_in_place).

Stub / template: when ``templates/plan_template.gpkg`` exists next to this
module (or a template path is passed) and it holds both a ``plan_points``
point layer and a ``plan_lines`` line layer, it is copied as the new plan
file - its fields (and any base features) become the starting point.
Otherwise the default schema below is created.

Everything here uses only sqlite3, so it is testable outside QGIS
(tests/test_plan_gpkg.py).
"""

import json
import os
import re
import shutil
import sqlite3
from datetime import date, datetime, timezone

PLAN_POINTS_LAYER = "plan_points"
PLAN_LINES_LAYER = "plan_lines"
INFO_TABLE = "project_info"
TEMPLATE_NAME = "plan_template.gpkg"
TEMPLATE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "templates", TEMPLATE_NAME)

PLAN_GROUP = "תכנון"          # layer-tree group of the planning layers
EXEC_GROUP = "ביצוע"          # layer-tree group of the execution (results) layers
PLAN_POINTS_NAME = "נקודות תכנון"
PLAN_LINES_NAME = "קווי תכנון"

SRS_ID = 2039
SRS_NAME = "Israel 1993 / Israeli TM Grid"
SRS_WKT = (
    'PROJCS["Israel 1993 / Israeli TM Grid",'
    'GEOGCS["Israel 1993",DATUM["Israel_1993",'
    'SPHEROID["GRS 1980",6378137,298.257222101,AUTHORITY["EPSG","7019"]],'
    'TOWGS84[-24.0024,-17.1032,-17.8444,-0.33077,-1.85269,1.66969,5.4248],'
    'AUTHORITY["EPSG","6141"]],'
    'PRIMEM["Greenwich",0,AUTHORITY["EPSG","8901"]],'
    'UNIT["degree",0.0174532925199433,AUTHORITY["EPSG","9122"]],'
    'AUTHORITY["EPSG","4141"]],'
    'PROJECTION["Transverse_Mercator"],'
    'PARAMETER["latitude_of_origin",31.7343936111111],'
    'PARAMETER["central_meridian",35.2045169444444],'
    'PARAMETER["scale_factor",1.0000067],'
    'PARAMETER["false_easting",219529.584],'
    'PARAMETER["false_northing",626907.39],'
    'UNIT["metre",1,AUTHORITY["EPSG","9001"]],'
    'AXIS["Easting",EAST],AXIS["Northing",NORTH],'
    'AUTHORITY["EPSG","2039"]]'
)

# Fixed State values of a planning point (נקודת עיגון)
FIXED_KNOWN = 1        # ידועה - known height, used as a fixed point
FIXED_UNKNOWN = 0      # לא ידועה - height to be determined
FIXED_STATE_LABELS = {FIXED_KNOWN: "ידועה (עיגון)", FIXED_UNKNOWN: "לא ידועה"}

# Default schema until a stub arrives: (name, SQL type, Hebrew alias)
POINT_FIELDS = [
    ("point_name", "TEXT", "שם נקודה"),
    ("point_code", "TEXT", "קוד נקודה"),
    ("height", "REAL", "גובה"),
    ("darga", "TEXT", "דרגה"),
    ("fixed_state", "INTEGER", "נקודת עיגון (ידועה / לא ידועה)"),
    ("notes", "TEXT", "הערות"),
]
LINE_FIELDS = [
    ("line_name", "TEXT", "שם קו"),
    ("from_point", "TEXT", "מנקודה"),
    ("to_point", "TEXT", "לנקודה"),
    ("leveling_class", "TEXT", "CLASS"),
    ("method", "TEXT", "METHOD"),
    ("notes", "TEXT", "הערות"),
]
FIELD_ALIASES = {n: a for n, _t, a in POINT_FIELDS + LINE_FIELDS}

CLASSES = ("H1", "H2", "H3", "H4", "H5", "H6")
METHODS = ("BF", "BFFB", "BBFF")
INFO_KEYS = ("project_name", "title", "survey_start", "survey_end",
             "leveling_class", "method", "created_utc")


# ---------------------------------------------------------------------------
# Names / project info
# ---------------------------------------------------------------------------

def plan_gpkg_name(project_name: str) -> str:
    """The project GeoPackage (planning + execution) of a New Project."""
    return f"{project_name}.gpkg"


def parse_iso_date(v):
    """'YYYY-MM-DD' -> date, anything else -> None."""
    if not isinstance(v, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v.strip()):
        return None
    try:
        return date.fromisoformat(v.strip())
    except ValueError:
        return None


def validate_survey_dates(start, end):
    """'' when the measurement period is valid, else a message."""
    s, e = parse_iso_date(start), parse_iso_date(end)
    if s is None:
        return "תאריך תחילת מדידה אינו תקין / invalid survey start date"
    if e is None:
        return "תאריך סוף מדידה אינו תקין / invalid survey end date"
    if e < s:
        return ("תאריך סוף המדידה קודם לתאריך התחלה / "
                "survey end date is before the start date")
    return ""


def sanitize_project_info(info) -> dict:
    """Type-check project details (a project file from someone else is
    untrusted).  Unknown keys are dropped, bad values become ''."""
    info = info if isinstance(info, dict) else {}
    out = {}
    for k in INFO_KEYS:
        v = info.get(k)
        out[k] = v.strip()[:200] if isinstance(v, str) else ""
    for k in ("survey_start", "survey_end"):
        if parse_iso_date(out[k]) is None:
            out[k] = ""
    if out["leveling_class"] not in CLASSES:
        out["leveling_class"] = ""
    if out["method"] not in METHODS:
        out["method"] = ""
    return out


# ---------------------------------------------------------------------------
# GeoPackage creation (sqlite3 only)
# ---------------------------------------------------------------------------

def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")[:-4] + "Z"


def _create_core(conn):
    conn.execute("PRAGMA application_id = 1196444487")   # 'GPKG'
    conn.execute("PRAGMA user_version = 10200")
    conn.execute(
        "CREATE TABLE gpkg_spatial_ref_sys ("
        "srs_name TEXT NOT NULL, srs_id INTEGER NOT NULL PRIMARY KEY, "
        "organization TEXT NOT NULL, organization_coordsys_id INTEGER NOT NULL, "
        "definition TEXT NOT NULL, description TEXT)")
    conn.executemany(
        "INSERT INTO gpkg_spatial_ref_sys VALUES (?,?,?,?,?,?)",
        [("Undefined cartesian SRS", -1, "NONE", -1, "undefined", None),
         ("Undefined geographic SRS", 0, "NONE", 0, "undefined", None),
         ("WGS 84 geodetic", 4326, "EPSG", 4326,
          'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563]],'
          'PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]]', None),
         (SRS_NAME, SRS_ID, "EPSG", SRS_ID, SRS_WKT, None)])
    conn.execute(
        "CREATE TABLE gpkg_contents ("
        "table_name TEXT NOT NULL PRIMARY KEY, data_type TEXT NOT NULL, "
        "identifier TEXT UNIQUE, description TEXT DEFAULT '', "
        "last_change DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), "
        "min_x DOUBLE, min_y DOUBLE, max_x DOUBLE, max_y DOUBLE, srs_id INTEGER, "
        "CONSTRAINT fk_gc_r_srs_id FOREIGN KEY (srs_id) "
        "REFERENCES gpkg_spatial_ref_sys(srs_id))")
    conn.execute(
        "CREATE TABLE gpkg_geometry_columns ("
        "table_name TEXT NOT NULL, column_name TEXT NOT NULL, "
        "geometry_type_name TEXT NOT NULL, srs_id INTEGER NOT NULL, "
        "z TINYINT NOT NULL, m TINYINT NOT NULL, "
        "CONSTRAINT pk_geom_cols PRIMARY KEY (table_name, column_name), "
        "CONSTRAINT fk_gc_tn FOREIGN KEY (table_name) REFERENCES gpkg_contents(table_name), "
        "CONSTRAINT fk_gc_srs FOREIGN KEY (srs_id) REFERENCES gpkg_spatial_ref_sys (srs_id))")


def _create_feature_table(conn, name, geom_type, fields, identifier):
    cols = ", ".join(f'"{n}" {t}' for n, t, _a in fields)
    conn.execute(f'CREATE TABLE "{name}" (fid INTEGER PRIMARY KEY AUTOINCREMENT, '
                 f'geom {geom_type}, {cols})')
    conn.execute(
        "INSERT INTO gpkg_contents (table_name, data_type, identifier, last_change, srs_id) "
        "VALUES (?, 'features', ?, ?, ?)", (name, identifier, _now_iso(), SRS_ID))
    conn.execute("INSERT INTO gpkg_geometry_columns VALUES (?, 'geom', ?, ?, 0, 0)",
                 (name, geom_type, SRS_ID))


def write_project_info(path, info) -> None:
    """(Re)write the project_info key/value table of the plan GeoPackage."""
    info = sanitize_project_info(info)
    conn = sqlite3.connect(path, timeout=10)
    try:
        with conn:
            conn.execute(f'DROP TABLE IF EXISTS "{INFO_TABLE}"')
            conn.execute(f'CREATE TABLE "{INFO_TABLE}" (fid INTEGER PRIMARY KEY '
                         'AUTOINCREMENT, "key" TEXT, "value" TEXT)')
            conn.executemany(f'INSERT INTO "{INFO_TABLE}" ("key","value") VALUES (?,?)',
                             [(k, json.dumps(info[k], ensure_ascii=False)) for k in INFO_KEYS])
            conn.execute(
                "INSERT OR REPLACE INTO gpkg_contents (table_name, data_type, identifier, "
                "last_change) VALUES (?, 'attributes', ?, ?)",
                (INFO_TABLE, INFO_TABLE, _now_iso()))
    finally:
        conn.close()


def read_project_info(path) -> dict:
    """Project details stored in a plan GeoPackage (sanitized; {} if none)."""
    if not path or not os.path.isfile(path):
        return {}
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
        try:
            rows = conn.execute(f'SELECT "key","value" FROM "{INFO_TABLE}"').fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return {}
    raw = {}
    for k, v in rows:
        try:
            raw[k] = json.loads(v)
        except (TypeError, ValueError):
            raw[k] = v
    return sanitize_project_info(raw)


def plan_layer_types(path) -> dict:
    """{table: geometry type name} of the feature tables of a GeoPackage."""
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
        try:
            rows = conn.execute("SELECT table_name, geometry_type_name "
                                "FROM gpkg_geometry_columns").fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return {}
    return {t: str(g).upper() for t, g in rows}


def is_valid_plan_gpkg(path) -> bool:
    """True when *path* holds a point plan_points and a line plan_lines layer."""
    if not path or not os.path.isfile(path):
        return False
    types = plan_layer_types(path)
    return (types.get(PLAN_POINTS_LAYER) in ("POINT", "MULTIPOINT")
            and types.get(PLAN_LINES_LAYER) in ("LINESTRING", "MULTILINESTRING"))


def create_plan_gpkg(path, info=None, template=None) -> str:
    """Create the planning GeoPackage at *path* (must not exist yet).

    *template*: a stub GeoPackage to start from; ``None`` = the plugin's
    ``templates/plan_template.gpkg`` when present.  A template that lacks
    the two plan layers is ignored and the default empty schema is created.
    Returns *path*.  Raises FileExistsError / OSError / sqlite3.Error.
    """
    if os.path.exists(path):
        raise FileExistsError(path)
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    tpl = TEMPLATE_PATH if template is None else template
    tmp = path + "~tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    try:
        if tpl and is_valid_plan_gpkg(tpl):
            shutil.copyfile(tpl, tmp)
        else:
            conn = sqlite3.connect(tmp)
            try:
                with conn:
                    _create_core(conn)
                    _create_feature_table(conn, PLAN_POINTS_LAYER, "POINT",
                                          POINT_FIELDS, PLAN_POINTS_NAME)
                    _create_feature_table(conn, PLAN_LINES_LAYER, "LINESTRING",
                                          LINE_FIELDS, PLAN_LINES_NAME)
            finally:
                conn.close()
        write_project_info(tmp, info or {})
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise
    return path


def add_plan_tables(path, info=None) -> str:
    """Add the empty planning layers (default schema) and project_info to
    an existing project GeoPackage - a project started from measurement
    files.  Existing tables are never touched.  Returns *path*."""
    if is_valid_plan_gpkg(path):
        return path
    conn = sqlite3.connect(path, timeout=10)
    try:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"gpkg_spatial_ref_sys", "gpkg_contents"} <= tables:
            raise ValueError(f"{path} is not a GeoPackage")
        clash = [t for t in (PLAN_POINTS_LAYER, PLAN_LINES_LAYER) if t in tables]
        if clash:
            raise ValueError("table(s) already exist: " + ", ".join(clash))
        with conn:
            conn.execute(
                "INSERT OR IGNORE INTO gpkg_spatial_ref_sys (srs_name, srs_id, organization, "
                "organization_coordsys_id, definition, description) VALUES (?,?,?,?,?,?)",
                (SRS_NAME, SRS_ID, "EPSG", SRS_ID, SRS_WKT, None))
            if "gpkg_geometry_columns" not in tables:
                conn.execute(
                    "CREATE TABLE gpkg_geometry_columns ("
                    "table_name TEXT NOT NULL, column_name TEXT NOT NULL, "
                    "geometry_type_name TEXT NOT NULL, srs_id INTEGER NOT NULL, "
                    "z TINYINT NOT NULL, m TINYINT NOT NULL, "
                    "CONSTRAINT pk_geom_cols PRIMARY KEY (table_name, column_name))")
            _create_feature_table(conn, PLAN_POINTS_LAYER, "POINT", POINT_FIELDS,
                                  PLAN_POINTS_NAME)
            _create_feature_table(conn, PLAN_LINES_LAYER, "LINESTRING", LINE_FIELDS,
                                  PLAN_LINES_NAME)
    finally:
        conn.close()
    write_project_info(path, info or {})
    return path


def template_available() -> bool:
    """Whether a valid stub template is installed with the plugin."""
    return is_valid_plan_gpkg(TEMPLATE_PATH)
