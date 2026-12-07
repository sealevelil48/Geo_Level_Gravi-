"""
Standalone test for the planning layers of the project GeoPackage
(geo_level_plan.py, one-file helpers of geo_level_gpkg.py) and the
20-character project name of the New Project dialog.

Run:  python tests/test_plan_gpkg.py

Checks:
  1. A new plan GPKG holds empty plan_points (POINT) / plan_lines
     (LINESTRING) layers in EPSG:2039 with the default fields.
  2. project_info round-trips and is sanitised (bad dates / class dropped).
  3. An existing file is never overwritten.
  4. A valid stub template is copied (fields + base features kept); an
     invalid one is ignored.
  5. Survey dates: end before start is rejected.
  6. Project folder name: <name up to 20 chars>_DD_MM_YYYY_H_MM.
  7. With GDAL (pyogrio) installed: the file opens as a GeoPackage, layers
     are EPSG:2039 and accept a new feature (what editing in QGIS does).
"""
import os
import sqlite3
import sys
import tempfile
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "GeoLevelQGIS"))

import geo_level_plan as gpl  # noqa: E402
from core_logic.project_naming import make_project_name, MAX_USER_NAME  # noqa: E402

FAILS = []


def check(cond, msg):
    print(("  OK   " if cond else "  FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def _cols(path, table):
    conn = sqlite3.connect(path)
    try:
        return [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')]
    finally:
        conn.close()


INFO = {"project_name": "K6177_02_12_2026_9_25", "title": "K6177",
        "survey_start": "2026-12-01", "survey_end": "2026-12-05",
        "leveling_class": "H3", "method": "BFFB",
        "created_utc": "2026-12-02T07:25:00+00:00"}


def test_create_default():
    d = tempfile.mkdtemp()
    p = gpl.create_plan_gpkg(os.path.join(d, "x.gpkg"), INFO, template="")
    types = gpl.plan_layer_types(p)
    check(types == {"plan_points": "POINT", "plan_lines": "LINESTRING"},
          f"layers + geometry types {types}")
    check(gpl.is_valid_plan_gpkg(p), "is_valid_plan_gpkg")
    check(_cols(p, "plan_points") == ["fid", "geom"] + [n for n, _t, _a in gpl.POINT_FIELDS],
          "plan_points fields")
    check(_cols(p, "plan_lines") == ["fid", "geom"] + [n for n, _t, _a in gpl.LINE_FIELDS],
          "plan_lines fields")
    conn = sqlite3.connect(p)
    try:
        srs = {r[0] for r in conn.execute("SELECT srs_id FROM gpkg_geometry_columns")}
        n = conn.execute("SELECT count(*) FROM plan_points").fetchone()[0]
        appid = conn.execute("PRAGMA application_id").fetchone()[0]
    finally:
        conn.close()
    check(srs == {2039}, "EPSG:2039")
    check(n == 0, "layers are empty")
    check(appid == 1196444487, "GPKG application_id")
    check(not os.path.exists(p + "~tmp"), "no temp file left")
    check(gpl.read_project_info(p) == INFO, "project_info round-trip")
    return p


def test_info_sanitising():
    bad = dict(INFO, survey_start="1/12/2026", leveling_class="H9", method="X",
               extra="ignored", title=123)
    out = gpl.sanitize_project_info(bad)
    check(out["survey_start"] == "" and out["leveling_class"] == "" and out["method"] == ""
          and out["title"] == "" and "extra" not in out, "bad values dropped")
    check(gpl.sanitize_project_info(None)["project_name"] == "", "None -> empty info")


def check_no_overwrite(p):
    try:
        gpl.create_plan_gpkg(p, INFO, template="")
        check(False, "existing file must not be overwritten")
    except FileExistsError:
        check(True, "existing file is never overwritten")


def check_template(p):
    d = tempfile.mkdtemp()
    # A stub = an existing plan with an extra field and one base point
    conn = sqlite3.connect(p)
    with conn:
        conn.execute('ALTER TABLE plan_points ADD COLUMN "stub_field" TEXT')
        conn.execute("INSERT INTO plan_points (point_name, stub_field) VALUES ('BM1','x')")
    conn.close()
    out = gpl.create_plan_gpkg(os.path.join(d, "y.gpkg"), dict(INFO, title="Y"),
                               template=p)
    check("stub_field" in _cols(out, "plan_points"), "template fields copied")
    conn = sqlite3.connect(out)
    n = conn.execute("SELECT count(*) FROM plan_points").fetchone()[0]
    conn.close()
    check(n == 1, "template base features copied")
    check(gpl.read_project_info(out)["title"] == "Y", "template gets the new project_info")

    junk = os.path.join(d, "junk.gpkg")
    sqlite3.connect(junk).execute("CREATE TABLE t (a)").connection.close()
    out2 = gpl.create_plan_gpkg(os.path.join(d, "z.gpkg"), INFO, template=junk)
    check(gpl.is_valid_plan_gpkg(out2) and "stub_field" not in _cols(out2, "plan_points"),
          "invalid template ignored -> default schema")


def test_one_file_helpers():
    import geo_level_gpkg as gp
    d = tempfile.mkdtemp()
    p = gpl.create_plan_gpkg(os.path.join(d, "one.gpkg"), INFO, template="")
    check(gp.foreign_tables(p) == ["plan_lines", "plan_points", "project_info"],
          f"plan tables are foreign to the execution save {gp.foreign_tables(p)}")
    gp.write_attribute_tables(p, [], {"project_name": "one"})   # lv_* in place
    check(gp.has_project_tables(p) and gpl.is_valid_plan_gpkg(p),
          "lv_* tables added next to the plan layers")
    check(gp.foreign_tables(p) == ["plan_lines", "plan_points", "project_info"],
          "lv_* tables are not foreign")
    conn = sqlite3.connect(p)
    with conn:
        conn.execute("INSERT INTO plan_points (point_name) VALUES ('BM9')")
    conn.close()
    c = gp.copy_gpkg(p, os.path.join(d, "copy.gpkg"))
    conn = sqlite3.connect(c)
    n = conn.execute("SELECT count(*) FROM plan_points").fetchone()[0]
    conn.close()
    check(n == 1 and gp.has_project_tables(c), "copy_gpkg keeps plan + execution tables")


def test_add_plan_tables():
    import geo_level_gpkg as gp
    d = tempfile.mkdtemp()
    p = os.path.join(d, "measured.gpkg")
    gp.write_attribute_tables(p, [], {"project_name": "m"})     # execution only
    gpl.add_plan_tables(p, {"project_name": "m", "leveling_class": "H4"})
    check(gpl.is_valid_plan_gpkg(p) and gp.has_project_tables(p),
          "planning layers added next to execution tables")
    check(gpl.read_project_info(p)["leveling_class"] == "H4", "project_info written")
    gpl.add_plan_tables(p)                                        # no-op
    check(gpl.is_valid_plan_gpkg(p), "adding twice is a no-op")
    try:
        import pyogrio
        check(pyogrio.read_info(p, layer="plan_points")["crs"] == "EPSG:2039",
              "added layer readable by GDAL in EPSG:2039")
    except ImportError:
        pass


def test_dates():
    check(gpl.validate_survey_dates("2026-12-01", "2026-12-05") == "", "valid period")
    check(gpl.validate_survey_dates("2026-12-01", "2026-12-01") == "", "one-day period")
    check(gpl.validate_survey_dates("2026-12-05", "2026-12-01") != "", "end before start")
    check(gpl.validate_survey_dates("", "2026-12-01") != "", "missing start")


def test_name():
    when = datetime(2026, 12, 2, 9, 5)
    n = make_project_name("Netanya North levelling", when, max_len=MAX_USER_NAME)
    check(n == "Netanya_North_levell_02_12_2026_9_05", f"20-char name: {n}")
    check(make_project_name("K6177", when, max_len=MAX_USER_NAME) == "K6177_02_12_2026_9_05",
          "short name")


def test_gdal():
    try:
        import pyogrio
        import numpy as np
    except ImportError:
        print("  SKIP GDAL checks (pyogrio not installed)")
        return
    d = tempfile.mkdtemp()
    p = gpl.create_plan_gpkg(os.path.join(d, "g.gpkg"), INFO, template="")
    info = pyogrio.read_info(p, layer="plan_points")
    check(info["crs"] == "EPSG:2039", f"GDAL CRS {info['crs']}")
    check(info["geometry_type"] == "Point", "GDAL geometry type")
    from pyogrio.raw import write
    import struct
    wkb = struct.pack("<BIdd", 1, 1, 180000.0, 650000.0)
    write(p, np.array([wkb], dtype=object), [np.array(["BM1"], dtype=object)],
          ["point_name"], layer="plan_points", driver="GPKG", append=True,
          geometry_type="Point", crs="EPSG:2039")
    check(pyogrio.read_info(p, layer="plan_points")["features"] == 1,
          "GDAL can add a feature (editing)")
    check(gpl.read_project_info(p)["title"] == "K6177", "project_info intact after edit")


def main():
    print("Planning GeoPackage")
    p = test_create_default()
    test_info_sanitising()
    check_no_overwrite(p)
    check_template(p)
    test_one_file_helpers()
    test_add_plan_tables()
    test_dates()
    test_name()
    test_gdal()
    print("\n" + ("ALL PASSED" if not FAILS else f"{len(FAILS)} FAILED"))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
