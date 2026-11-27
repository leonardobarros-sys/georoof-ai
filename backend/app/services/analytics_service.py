import json
import math
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Any

from pyproj import CRS, Geod
from shapely.geometry import GeometryCollection, MultiPolygon, Polygon, shape
from shapely.ops import transform as shapely_transform, unary_union
from shapely.validation import make_valid
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.models import AreaOfInterest, DetectionRun, ImageAsset, Project, RoofPolygon

_WGS84_GEOD = Geod(ellps="WGS84")

AREA_BUCKETS: list[tuple[str, str, float, float | None]] = [
    ("lt_50", "< 50 m²", 0.0, 50.0),
    ("50_100", "50–100 m²", 50.0, 100.0),
    ("100_200", "100–200 m²", 100.0, 200.0),
    ("200_500", "200–500 m²", 200.0, 500.0),
    ("gt_500", "> 500 m²", 500.0, None),
]

VALID_AOI_CATEGORIES = {"bairro", "quadra", "lote", "setor_censitario", "custom"}


def resolve_metric_srid(crs_str: str | None, lon: float | None = None, lat: float | None = None) -> int | None:
    """
    Return an EPSG SRID if the CRS string is a local projected metric CRS (e.g. UTM SIRGAS/WGS84)
    whose area of use covers the target (lon, lat). Avoids Mercator distortion (EPSG:3857/3395).
    """
    if not crs_str or not crs_str.strip():
        return None
    try:
        crs = CRS.from_user_input(crs_str.strip())
        if not crs.is_projected:
            return None
        axis_info = crs.axis_info
        if not axis_info:
            return None
        unit = (axis_info[0].unit_name or "").strip().lower()
        if unit not in {"metre", "meter", "metres", "meters", "m"}:
            return None
        epsg = crs.to_epsg()
        if epsg is None or epsg in {3857, 3395, 900913}:
            return None
        if lon is not None and lat is not None and crs.area_of_use is not None:
            aou = crs.area_of_use
            if not (aou.west - 3.0 <= lon <= aou.east + 3.0 and aou.south - 3.0 <= lat <= aou.north + 3.0):
                return None
        return int(epsg)
    except Exception:
        return None


def compute_metric_area_and_perimeter(
    db: Session,
    geom_4326: Polygon | MultiPolygon,
    image_crs: str | None = None,
) -> tuple[float, float]:
    """
    Compute accurate metric area_m2 and perimeter_m in PostGIS.
    Uses the image's projected metric SRID (e.g. UTM) when available in PostGIS spatial_ref_sys
    and covering the geometry centroid, falling back to PostGIS WGS84 spheroid geography
    (ST_Area(geom::geography)) and pyproj Geod.
    """
    wkt = geom_4326.wkt
    centroid = geom_4326.centroid
    metric_srid = resolve_metric_srid(image_crs, lon=centroid.x, lat=centroid.y)

    if metric_srid is not None:
        try:
            exists = db.execute(
                text("SELECT 1 FROM spatial_ref_sys WHERE srid = :srid LIMIT 1"),
                {"srid": metric_srid},
            ).scalar()
            if exists:
                row = db.execute(
                    text(
                        "WITH g AS (SELECT ST_Transform(ST_MakeValid(ST_GeomFromText(:wkt, 4326)), :srid) AS geom) "
                        "SELECT ST_Area(geom) AS area_m2, ST_Perimeter(geom) AS perimeter_m FROM g"
                    ),
                    {"wkt": wkt, "srid": metric_srid},
                ).fetchone()
                if row and row[0] is not None and row[1] is not None:
                    area_val = float(row[0])
                    perim_val = float(row[1])
                    if math.isfinite(area_val) and math.isfinite(perim_val) and area_val > 0:
                        return round(area_val, 2), round(perim_val, 2)
        except Exception:
            db.rollback()

    try:
        row = db.execute(
            text(
                "WITH g AS (SELECT ST_MakeValid(ST_GeomFromText(:wkt, 4326))::geography AS geog) "
                "SELECT ST_Area(geog) AS area_m2, ST_Perimeter(geog) AS perimeter_m FROM g"
            ),
            {"wkt": wkt},
        ).fetchone()
        if row and row[0] is not None and row[1] is not None:
            return round(float(row[0]), 2), round(float(row[1]), 2)
    except Exception:
        db.rollback()

    area, perimeter = _WGS84_GEOD.geometry_area_perimeter(geom_4326)
    return round(abs(float(area)), 2), round(abs(float(perimeter)), 2)


def _strip_z(geom: Any) -> Any:
    if geom is None or geom.is_empty:
        return geom
    if getattr(geom, "has_z", False):
        return shapely_transform(lambda x, y, *_z: (x, y), geom)
    return geom


def _collect_polygons(geom: Any, out: list[Polygon]) -> None:
    if geom is None or geom.is_empty:
        return
    if isinstance(geom, Polygon):
        if geom.is_valid and not geom.is_empty and geom.area > 0:
            out.append(geom)
    elif isinstance(geom, (MultiPolygon, GeometryCollection)):
        for sub in geom.geoms:
            _collect_polygons(sub, out)


def _repair_to_multipolygon(geom: Any) -> MultiPolygon | None:
    if geom is None or geom.is_empty:
        return None
    geom = _strip_z(geom)
    try:
        if not geom.is_valid:
            geom = make_valid(geom)
    except Exception:
        try:
            geom = geom.buffer(0)
        except Exception:
            return None

    polygons: list[Polygon] = []
    _collect_polygons(geom, polygons)
    if not polygons:
        return None
    merged = unary_union(polygons)
    repaired_polys: list[Polygon] = []
    _collect_polygons(merged, repaired_polys)
    if not repaired_polys:
        return None
    return MultiPolygon(repaired_polys)


def normalize_multipolygon_4326(geojson_obj: dict) -> MultiPolygon:
    """
    Parse, strip Z, repair, and validate a GeoJSON Polygon, MultiPolygon, Feature, or FeatureCollection
    in EPSG:4326 and return a valid MultiPolygon.
    """
    if not isinstance(geojson_obj, dict):
        raise ValueError("A geometria GeoJSON deve ser um objeto JSON válido.")

    gtype = geojson_obj.get("type")
    geometries: list[Any] = []

    if gtype == "FeatureCollection":
        features = geojson_obj.get("features")
        if not isinstance(features, list) or not features:
            raise ValueError("FeatureCollection não contém feições.")
        for feat in features:
            if isinstance(feat, dict) and isinstance(feat.get("geometry"), dict):
                geometries.append(shape(feat["geometry"]))
    elif gtype == "Feature":
        geom_dict = geojson_obj.get("geometry")
        if not isinstance(geom_dict, dict):
            raise ValueError("Feature GeoJSON sem campo 'geometry'.")
        geometries.append(shape(geom_dict))
    else:
        try:
            geometries.append(shape(geojson_obj))
        except Exception as exc:
            raise ValueError(f"Não foi possível interpretar a geometria GeoJSON: {exc}") from exc

    if not geometries:
        raise ValueError("Nenhuma geometria poligonal encontrada no GeoJSON.")

    combined = unary_union(geometries) if len(geometries) > 1 else geometries[0]
    mp = _repair_to_multipolygon(combined)
    if mp is None or mp.is_empty or not mp.is_valid:
        raise ValueError("A geometria da AOI deve conter ao menos um polígono válido e não vazio.")

    minx, miny, maxx, maxy = mp.bounds
    if not all(math.isfinite(v) for v in (minx, miny, maxx, maxy)):
        raise ValueError("A geometria da AOI contém coordenadas inválidas (NaN/Inf).")
    if minx < -180.5 or maxx > 180.5 or miny < -90.5 or maxy > 90.5:
        raise ValueError("As coordenadas da AOI estão fora dos limites WGS84 (EPSG:4326).")

    return mp


def _reproject_vector_file_to_geojson(src_path: Path, dst_geojson: Path) -> dict:
    cmd = [
        "ogr2ogr",
        "-f",
        "GeoJSON",
        "-t_srs",
        "EPSG:4326",
        "-makevalid",
        str(dst_geojson),
        str(src_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0 or not dst_geojson.exists():
        err = (proc.stderr or proc.stdout or "erro desconhecido no ogr2ogr").strip()
        raise ValueError(f"Falha ao ler/reprojetar arquivo vetorial com GDAL: {err}")
    return json.loads(dst_geojson.read_text(encoding="utf-8"))


def parse_aoi_upload(filename: str, content: bytes) -> tuple[MultiPolygon, str, dict]:
    """
    Parse an uploaded GeoJSON (.geojson/.json) or GeoPackage (.gpkg) file into a MultiPolygon (EPSG:4326).
    Returns (multipolygon, source_tag, extracted_properties).
    """
    if not content:
        raise ValueError("O arquivo enviado está vazio.")

    suffix = Path(filename or "").suffix.lower()
    if suffix not in {".geojson", ".json", ".gpkg"}:
        raise ValueError("Formato não suportado para AOI. Envie um arquivo .geojson, .json ou .gpkg.")

    extracted_props: dict[str, Any] = {}
    if suffix == ".gpkg":
        with tempfile.TemporaryDirectory(prefix="georoof_aoi_") as tmpdir:
            src_path = Path(tmpdir) / f"input{suffix}"
            dst_path = Path(tmpdir) / "output.geojson"
            src_path.write_bytes(content)
            geojson_data = _reproject_vector_file_to_geojson(src_path, dst_path)
            if geojson_data.get("type") == "FeatureCollection":
                feats = geojson_data.get("features") or []
                if feats and isinstance(feats[0], dict) and isinstance(feats[0].get("properties"), dict):
                    extracted_props = dict(feats[0]["properties"])
            mp = normalize_multipolygon_4326(geojson_data)
            return mp, "gpkg", extracted_props

    # GeoJSON / JSON
    try:
        raw_text = content.decode("utf-8-sig")
        geojson_data = json.loads(raw_text)
    except Exception as exc:
        raise ValueError(f"Arquivo GeoJSON inválido: {exc}") from exc

    if isinstance(geojson_data, dict):
        if geojson_data.get("type") == "Feature" and isinstance(geojson_data.get("properties"), dict):
            extracted_props = dict(geojson_data["properties"])
        elif geojson_data.get("type") == "FeatureCollection":
            feats = geojson_data.get("features") or []
            if feats and isinstance(feats[0], dict) and isinstance(feats[0].get("properties"), dict):
                extracted_props = dict(feats[0]["properties"])

    try:
        mp = normalize_multipolygon_4326(geojson_data)
        return mp, "geojson", extracted_props
    except ValueError:
        # Fallback: GeoJSON may carry a projected CRS; let ogr2ogr reproject to EPSG:4326
        with tempfile.TemporaryDirectory(prefix="georoof_aoi_") as tmpdir:
            src_path = Path(tmpdir) / "input.geojson"
            dst_path = Path(tmpdir) / "output.geojson"
            src_path.write_bytes(content)
            reproj = _reproject_vector_file_to_geojson(src_path, dst_path)
            mp = normalize_multipolygon_4326(reproj)
            return mp, "geojson", extracted_props


def build_area_distribution(areas: list[float]) -> list[dict]:
    total_count = len(areas)
    buckets: list[dict] = []
    for key, label, min_m2, max_m2 in AREA_BUCKETS:
        if max_m2 is None:
            matched = [a for a in areas if a >= min_m2]
        else:
            matched = [a for a in areas if min_m2 <= a < max_m2]
        cnt = len(matched)
        area_sum = sum(matched)
        pct = (cnt / total_count * 100.0) if total_count > 0 else 0.0
        buckets.append(
            {
                "key": key,
                "label": label,
                "min_m2": min_m2,
                "max_m2": max_m2,
                "count": cnt,
                "total_area_m2": round(area_sum, 2),
                "percentage": round(pct, 1),
            }
        )
    return buckets


def _compute_aoi_breakdown_for_runs(
    db: Session,
    project_id: uuid.UUID,
    run_ids: list[uuid.UUID],
    include_rejected: bool = False,
    min_confidence: float | None = None,
) -> list[dict]:
    aois = (
        db.query(AreaOfInterest)
        .filter(AreaOfInterest.project_id == project_id)
        .order_by(AreaOfInterest.created_at.desc())
        .all()
    )
    if not aois:
        return []

    if not run_ids:
        return [
            {
                "aoi_id": aoi.id,
                "aoi_name": aoi.name,
                "category": aoi.category,
                "aoi_area_m2": round(float(aoi.area_m2), 2),
                "aoi_area_ha": round(float(aoi.area_m2) / 10000.0, 4),
                "roof_count": 0,
                "built_area_m2": 0.0,
                "built_area_ha": 0.0,
                "occupation_rate_pct": 0.0,
                "mean_roof_area_m2": 0.0,
            }
            for aoi in aois
        ]

    run_id_strs = [str(rid) for rid in run_ids]
    status_clause = "" if include_rejected else "AND rp.review_status <> 'rejected'"
    conf_clause = "" if min_confidence is None else "AND (rp.source = 'manual' OR rp.confidence >= :min_conf)"

    sql = text(
        f"""
        WITH clipped AS (
            SELECT
                a.id AS aoi_id,
                rp.id AS roof_id,
                ST_Intersection(ST_MakeValid(rp.geometry), ST_MakeValid(a.geometry)) AS inter_geom
            FROM aois a
            JOIN roof_polygons rp
              ON rp.run_id = ANY(CAST(:run_ids AS uuid[]))
             AND ST_Intersects(rp.geometry, a.geometry)
            WHERE a.project_id = :project_id
              {status_clause}
              {conf_clause}
        ),
        valid_clipped AS (
            SELECT
                aoi_id,
                roof_id,
                inter_geom,
                ST_Area(inter_geom::geography) AS inter_area_m2
            FROM clipped
            WHERE NOT ST_IsEmpty(inter_geom)
              AND GeometryType(inter_geom) IN ('POLYGON', 'MULTIPOLYGON', 'GEOMETRYCOLLECTION')
        ),
        agg AS (
            SELECT
                aoi_id,
                COUNT(DISTINCT roof_id) AS roof_count,
                COALESCE(SUM(inter_area_m2), 0.0) AS sum_area_m2,
                COALESCE(ST_Area(ST_Union(inter_geom)::geography), 0.0) AS union_area_m2
            FROM valid_clipped
            WHERE inter_area_m2 > 0.05
            GROUP BY aoi_id
        )
        SELECT
            a.id,
            a.name,
            a.category,
            a.area_m2,
            COALESCE(agg.roof_count, 0) AS roof_count,
            COALESCE(agg.sum_area_m2, 0.0) AS sum_area_m2,
            COALESCE(agg.union_area_m2, 0.0) AS union_area_m2
        FROM aois a
        LEFT JOIN agg ON agg.aoi_id = a.id
        WHERE a.project_id = :project_id
        ORDER BY a.created_at DESC
        """
    )
    params: dict[str, Any] = {"project_id": str(project_id), "run_ids": run_id_strs}
    if min_confidence is not None:
        params["min_conf"] = float(min_confidence)

    rows = db.execute(sql, params).fetchall()
    breakdown: list[dict] = []
    for row in rows:
        aoi_area = float(row[3] or 0.0)
        roof_count = int(row[4] or 0)
        sum_area = float(row[5] or 0.0)
        union_area = float(row[6] or 0.0)
        effective_built = union_area if union_area > 0 else sum_area
        occ_pct = min(100.0, (effective_built / aoi_area * 100.0)) if aoi_area > 0 else 0.0
        mean_area = (sum_area / roof_count) if roof_count > 0 else 0.0
        breakdown.append(
            {
                "aoi_id": row[0],
                "aoi_name": row[1],
                "category": row[2],
                "aoi_area_m2": round(aoi_area, 2),
                "aoi_area_ha": round(aoi_area / 10000.0, 4),
                "roof_count": roof_count,
                "built_area_m2": round(sum_area, 2),
                "built_area_ha": round(sum_area / 10000.0, 4),
                "occupation_rate_pct": round(occ_pct, 2),
                "mean_roof_area_m2": round(mean_area, 2),
            }
        )
    return breakdown


def compute_detection_summary(
    db: Session,
    run: DetectionRun,
    image: ImageAsset,
    aoi: AreaOfInterest | None = None,
    include_rejected: bool = False,
    min_confidence: float | None = None,
) -> dict:
    """Compute full Stage D5 built-up area analytics for a DetectionRun (optionally clipped by an AOI)."""
    conf_clause = "" if min_confidence is None else "AND (rp.source = 'manual' OR rp.confidence >= :min_conf)"
    params: dict[str, Any] = {"run_id": str(run.id)}
    if min_confidence is not None:
        params["min_conf"] = float(min_confidence)

    if aoi is not None:
        params["aoi_id"] = str(aoi.id)
        rows = db.execute(
            text(
                f"""
                WITH clipped AS (
                    SELECT
                        rp.id,
                        rp.review_status,
                        rp.source,
                        rp.perimeter_m,
                        ST_Intersection(ST_MakeValid(rp.geometry), ST_MakeValid(a.geometry)) AS inter_geom
                    FROM roof_polygons rp
                    JOIN aois a ON a.id = :aoi_id
                    WHERE rp.run_id = :run_id
                      AND ST_Intersects(rp.geometry, a.geometry)
                      {conf_clause}
                )
                SELECT
                    id,
                    review_status,
                    source,
                    ST_Area(inter_geom::geography) AS eff_area_m2,
                    ST_Perimeter(inter_geom::geography) AS eff_perimeter_m
                FROM clipped
                WHERE NOT ST_IsEmpty(inter_geom)
                  AND ST_Area(inter_geom::geography) > 0.05
                """
            ),
            params,
        ).fetchall()
    else:
        rows = db.execute(
            text(
                f"""
                SELECT
                    rp.id,
                    rp.review_status,
                    rp.source,
                    rp.area_m2 AS eff_area_m2,
                    rp.perimeter_m AS eff_perimeter_m
                FROM roof_polygons rp
                WHERE rp.run_id = :run_id
                  {conf_clause}
                """
            ),
            params,
        ).fetchall()

    rejected_roofs = 0
    approved_roofs = 0
    edited_roofs = 0
    unreviewed_roofs = 0
    manual_roofs = 0
    counted_areas: list[float] = []
    total_perimeter_m = 0.0

    for _id, review_status, source, area_val, perim_val in rows:
        area_f = float(area_val or 0.0)
        perim_f = float(perim_val or 0.0)
        if review_status == "rejected":
            rejected_roofs += 1
            if not include_rejected:
                continue
        elif review_status == "approved":
            approved_roofs += 1
        elif review_status == "edited":
            edited_roofs += 1
        else:
            unreviewed_roofs += 1

        if source == "manual":
            manual_roofs += 1

        counted_areas.append(area_f)
        total_perimeter_m += perim_f

    total_roofs = len(counted_areas)
    total_area_m2 = sum(counted_areas)
    if counted_areas:
        sorted_areas = sorted(counted_areas)
        mid = len(sorted_areas) // 2
        if len(sorted_areas) % 2 == 1:
            median_area = sorted_areas[mid]
        else:
            median_area = (sorted_areas[mid - 1] + sorted_areas[mid]) / 2.0
        mean_area = total_area_m2 / total_roofs
        min_area = sorted_areas[0]
        max_area = sorted_areas[-1]
    else:
        mean_area = median_area = min_area = max_area = 0.0

    aoi_ref = None
    aoi_area_m2 = None
    aoi_area_ha = None
    occupation_rate_pct = None

    if aoi is not None:
        aoi_area_m2 = round(float(aoi.area_m2), 2)
        aoi_area_ha = round(float(aoi.area_m2) / 10000.0, 4)
        aoi_ref = {
            "id": aoi.id,
            "name": aoi.name,
            "category": aoi.category,
            "area_m2": aoi_area_m2,
            "area_ha": aoi_area_ha,
        }
        status_clause = "" if include_rejected else "AND rp.review_status <> 'rejected'"
        union_area = db.execute(
            text(
                f"""
                WITH clipped AS (
                    SELECT ST_Intersection(ST_MakeValid(rp.geometry), ST_MakeValid(a.geometry)) AS inter_geom
                    FROM roof_polygons rp
                    JOIN aois a ON a.id = :aoi_id
                    WHERE rp.run_id = :run_id
                      AND ST_Intersects(rp.geometry, a.geometry)
                      {status_clause}
                      {conf_clause}
                )
                SELECT COALESCE(ST_Area(ST_Union(inter_geom)::geography), 0.0)
                FROM clipped
                WHERE NOT ST_IsEmpty(inter_geom)
                """
            ),
            params,
        ).scalar()
        effective_union = float(union_area or 0.0)
        if aoi.area_m2 > 0:
            occupation_rate_pct = round(min(100.0, (effective_union / float(aoi.area_m2)) * 100.0), 2)
        else:
            occupation_rate_pct = 0.0

    aoi_breakdown = _compute_aoi_breakdown_for_runs(
        db,
        project_id=run.project_id,
        run_ids=[run.id],
        include_rejected=include_rejected,
        min_confidence=min_confidence,
    )

    profile_label = None
    if isinstance(run.params, dict):
        profile_label = run.params.get("analysis_profile_label") or run.params.get("analysis_profile")

    return {
        "run_id": run.id,
        "project_id": run.project_id,
        "image_id": run.image_id,
        "image_filename": image.original_filename,
        "image_crs": image.crs,
        "resolution_meters_approx": image.resolution_meters_approx,
        "acquisition_date": image.acquisition_date,
        "model_name": run.model_name,
        "model_version": run.model_version,
        "analysis_profile": str(profile_label) if profile_label else None,
        "created_at": run.created_at,
        "include_rejected": include_rejected,
        "aoi": aoi_ref,
        "total_roofs": total_roofs,
        "rejected_roofs": rejected_roofs,
        "approved_roofs": approved_roofs,
        "edited_roofs": edited_roofs,
        "unreviewed_roofs": unreviewed_roofs,
        "manual_roofs": manual_roofs,
        "total_area_m2": round(total_area_m2, 2),
        "total_area_ha": round(total_area_m2 / 10000.0, 4),
        "total_perimeter_m": round(total_perimeter_m, 2),
        "mean_area_m2": round(mean_area, 2),
        "median_area_m2": round(median_area, 2),
        "min_area_m2": round(min_area, 2),
        "max_area_m2": round(max_area, 2),
        "aoi_area_m2": aoi_area_m2,
        "aoi_area_ha": aoi_area_ha,
        "occupation_rate_pct": occupation_rate_pct,
        "area_distribution": build_area_distribution(counted_areas),
        "aoi_breakdown": aoi_breakdown,
    }


def compute_project_analytics(
    db: Session,
    project: Project,
    include_rejected: bool = False,
) -> dict:
    """Compute consolidated built-up area analytics across a project's latest completed run per image and per AOI."""
    images = (
        db.query(ImageAsset)
        .filter(ImageAsset.project_id == project.id)
        .order_by(ImageAsset.created_at.desc())
        .all()
    )
    completed_runs = (
        db.query(DetectionRun)
        .filter(DetectionRun.project_id == project.id, DetectionRun.status == "completed")
        .order_by(DetectionRun.created_at.desc())
        .all()
    )

    latest_run_by_image: dict[uuid.UUID, DetectionRun] = {}
    for run in completed_runs:
        if run.image_id not in latest_run_by_image:
            latest_run_by_image[run.image_id] = run

    active_run_ids = [run.id for run in latest_run_by_image.values()]

    all_areas: list[float] = []
    areas_by_run: dict[uuid.UUID, list[float]] = {rid: [] for rid in active_run_ids}

    if active_run_ids:
        query = db.query(RoofPolygon.run_id, RoofPolygon.area_m2).filter(
            RoofPolygon.run_id.in_(active_run_ids)
        )
        if not include_rejected:
            query = query.filter(RoofPolygon.review_status != "rejected")
        for run_id, area_val in query.all():
            area_f = float(area_val or 0.0)
            all_areas.append(area_f)
            areas_by_run.setdefault(run_id, []).append(area_f)

    image_items: list[dict] = []
    for img in images:
        run = latest_run_by_image.get(img.id)
        if run is not None:
            run_areas = areas_by_run.get(run.id, [])
            built_m2 = sum(run_areas)
            cnt = len(run_areas)
            image_items.append(
                {
                    "image_id": img.id,
                    "image_filename": img.original_filename,
                    "acquisition_date": img.acquisition_date,
                    "resolution_meters_approx": img.resolution_meters_approx,
                    "latest_run_id": run.id,
                    "model_name": run.model_name,
                    "run_created_at": run.created_at,
                    "roof_count": cnt,
                    "built_area_m2": round(built_m2, 2),
                    "built_area_ha": round(built_m2 / 10000.0, 4),
                    "mean_area_m2": round(built_m2 / cnt, 2) if cnt > 0 else 0.0,
                }
            )
        else:
            image_items.append(
                {
                    "image_id": img.id,
                    "image_filename": img.original_filename,
                    "acquisition_date": img.acquisition_date,
                    "resolution_meters_approx": img.resolution_meters_approx,
                    "latest_run_id": None,
                    "model_name": None,
                    "run_created_at": None,
                    "roof_count": 0,
                    "built_area_m2": 0.0,
                    "built_area_ha": 0.0,
                    "mean_area_m2": 0.0,
                }
            )

    total_roofs = len(all_areas)
    total_area_m2 = sum(all_areas)
    if all_areas:
        sorted_all = sorted(all_areas)
        mid = len(sorted_all) // 2
        median_area = (
            sorted_all[mid]
            if len(sorted_all) % 2 == 1
            else (sorted_all[mid - 1] + sorted_all[mid]) / 2.0
        )
        mean_area = total_area_m2 / total_roofs
    else:
        mean_area = median_area = 0.0

    aoi_breakdown = _compute_aoi_breakdown_for_runs(
        db,
        project_id=project.id,
        run_ids=active_run_ids,
        include_rejected=include_rejected,
    )

    return {
        "project_id": project.id,
        "project_name": project.name,
        "municipality": project.municipality,
        "state": project.state,
        "include_rejected": include_rejected,
        "total_images": len(images),
        "analyzed_images": len(latest_run_by_image),
        "total_aois": len(aoi_breakdown),
        "total_roofs": total_roofs,
        "total_area_m2": round(total_area_m2, 2),
        "total_area_ha": round(total_area_m2 / 10000.0, 4),
        "mean_area_m2": round(mean_area, 2),
        "median_area_m2": round(median_area, 2),
        "area_distribution": build_area_distribution(all_areas),
        "images": image_items,
        "aoi_breakdown": aoi_breakdown,
    }
