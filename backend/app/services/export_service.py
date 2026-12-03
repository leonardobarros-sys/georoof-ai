import csv
import io
import json
import re
import subprocess
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from geoalchemy2.shape import to_shape
from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.models import AreaOfInterest, DetectionRun, ImageAsset, Project
from app.services.analytics_service import compute_detection_summary

STATUS_LABELS_PT = {
    "approved": "Aprovado",
    "edited": "Editado",
    "unreviewed": "Pendente",
    "rejected": "Rejeitado",
}

SOURCE_LABELS_PT = {
    "ai": "IA",
    "manual": "Manual",
}

CATEGORY_LABELS_PT = {
    "bairro": "Bairro",
    "quadra": "Quadra",
    "lote": "Lote",
    "setor_censitario": "Setor Censitário",
    "custom": "Personalizada",
}


def _slugify(value: str, max_len: int = 40) -> str:
    stem = Path(value).stem if "." in value else value
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", stem).strip("_").lower()
    return (cleaned or "georoof")[:max_len]


def _make_base_filename(image: ImageAsset, run: DetectionRun, aoi: AreaOfInterest | None = None) -> str:
    base = f"georoof_{_slugify(image.original_filename, 30)}_{str(run.id)[:8]}"
    if aoi is not None:
        base = f"{base}_{_slugify(aoi.name, 20)}"
    return base


def query_export_roofs(
    db: Session,
    run: DetectionRun,
    image: ImageAsset,
    aoi: AreaOfInterest | None = None,
    include_rejected: bool = False,
    min_confidence: float | None = None,
) -> list[dict[str, Any]]:
    status_clause = "" if include_rejected else "AND rp.review_status <> 'rejected'"
    conf_clause = "" if min_confidence is None else "AND (rp.source = 'manual' OR rp.confidence >= :min_conf)"
    params: dict[str, Any] = {"run_id": str(run.id)}
    if min_confidence is not None:
        params["min_conf"] = float(min_confidence)

    if aoi is not None:
        params["aoi_id"] = str(aoi.id)
        sql = text(
            f"""
            SELECT
                rp.id,
                rp.run_id,
                rp.project_id,
                rp.image_id,
                rp.area_m2,
                rp.perimeter_m,
                rp.confidence,
                rp.source,
                rp.review_status,
                rp.created_at,
                rp.updated_at,
                ST_Y(ST_Centroid(rp.geometry)) AS centroid_lat,
                ST_X(ST_Centroid(rp.geometry)) AS centroid_lon,
                ST_AsGeoJSON(rp.geometry) AS geom_json,
                ST_Area(ST_Intersection(ST_MakeValid(rp.geometry), ST_MakeValid(a.geometry))::geography) AS area_in_aoi_m2
            FROM roof_polygons rp
            JOIN aois a ON a.id = :aoi_id
            WHERE rp.run_id = :run_id
              AND ST_Intersects(rp.geometry, a.geometry)
              {status_clause}
              {conf_clause}
            ORDER BY rp.area_m2 DESC
            """
        )
    else:
        sql = text(
            f"""
            SELECT
                rp.id,
                rp.run_id,
                rp.project_id,
                rp.image_id,
                rp.area_m2,
                rp.perimeter_m,
                rp.confidence,
                rp.source,
                rp.review_status,
                rp.created_at,
                rp.updated_at,
                ST_Y(ST_Centroid(rp.geometry)) AS centroid_lat,
                ST_X(ST_Centroid(rp.geometry)) AS centroid_lon,
                ST_AsGeoJSON(rp.geometry) AS geom_json,
                NULL::double precision AS area_in_aoi_m2
            FROM roof_polygons rp
            WHERE rp.run_id = :run_id
              {status_clause}
              {conf_clause}
            ORDER BY rp.area_m2 DESC
            """
        )

    rows = db.execute(sql, params).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        area_m2 = round(float(row[4] or 0.0), 2)
        area_in_aoi = round(float(row[14]), 2) if row[14] is not None else None
        if aoi is not None and (area_in_aoi is None or area_in_aoi <= 0.05):
            continue
        result.append(
            {
                "id": str(row[0]),
                "run_id": str(row[1]),
                "project_id": str(row[2]),
                "image_id": str(row[3]),
                "image_filename": image.original_filename,
                "area_m2": area_m2,
                "area_ha": round(area_m2 / 10000.0, 6),
                "area_in_aoi_m2": area_in_aoi,
                "perimeter_m": round(float(row[5] or 0.0), 2),
                "confidence": round(float(row[6]), 4) if row[6] is not None else None,
                "source": str(row[7]),
                "review_status": str(row[8]),
                "created_at": row[9].isoformat() if hasattr(row[9], "isoformat") else str(row[9]),
                "updated_at": row[10].isoformat() if hasattr(row[10], "isoformat") else str(row[10]),
                "centroid_lat": round(float(row[11]), 7) if row[11] is not None else None,
                "centroid_lon": round(float(row[12]), 7) if row[12] is not None else None,
                "aoi_name": aoi.name if aoi is not None else None,
                "geometry": json.loads(row[13]),
            }
        )
    return result


def build_geojson_export(
    db: Session,
    run: DetectionRun,
    image: ImageAsset,
    aoi: AreaOfInterest | None = None,
    include_rejected: bool = False,
    min_confidence: float | None = None,
) -> tuple[bytes, str, str]:
    records = query_export_roofs(db, run, image, aoi, include_rejected, min_confidence)
    features = []
    for rec in records:
        props = {k: v for k, v in rec.items() if k != "geometry"}
        features.append(
            {
                "type": "Feature",
                "id": rec["id"],
                "geometry": rec["geometry"],
                "properties": props,
            }
        )
    payload = {
        "type": "FeatureCollection",
        "name": _make_base_filename(image, run, aoi),
        "metadata": {
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "run_id": str(run.id),
            "image_filename": image.original_filename,
            "model_name": run.model_name,
            "model_version": run.model_version,
            "aoi_name": aoi.name if aoi else None,
            "include_rejected": include_rejected,
            "total_features": len(features),
        },
        "features": features,
    }
    raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    filename = f"{_make_base_filename(image, run, aoi)}.geojson"
    return raw, filename, "application/geo+json; charset=utf-8"


def build_csv_export(
    db: Session,
    run: DetectionRun,
    image: ImageAsset,
    aoi: AreaOfInterest | None = None,
    include_rejected: bool = False,
    min_confidence: float | None = None,
) -> tuple[bytes, str, str]:
    records = query_export_roofs(db, run, image, aoi, include_rejected, min_confidence)
    buf = io.StringIO()
    fieldnames = [
        "id",
        "image_filename",
        "run_id",
        "area_m2",
        "area_ha",
        "area_in_aoi_m2",
        "perimeter_m",
        "confidence",
        "source",
        "review_status",
        "centroid_lat",
        "centroid_lon",
        "aoi_name",
        "created_at",
        "updated_at",
    ]
    writer = csv.DictWriter(buf, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for rec in records:
        writer.writerow(rec)
    # UTF-8 BOM garante que o Microsoft Excel abra nomes acentuados corretamente
    raw = ("\ufeff" + buf.getvalue()).encode("utf-8")
    filename = f"{_make_base_filename(image, run, aoi)}.csv"
    return raw, filename, "text/csv; charset=utf-8"


def _run_ogr2ogr(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "erro desconhecido no ogr2ogr").strip()
        raise RuntimeError(f"Falha ao converter vetor com ogr2ogr: {err}")


def build_gpkg_export(
    db: Session,
    run: DetectionRun,
    image: ImageAsset,
    aoi: AreaOfInterest | None = None,
    include_rejected: bool = False,
    min_confidence: float | None = None,
) -> tuple[bytes, str, str]:
    records = query_export_roofs(db, run, image, aoi, include_rejected, min_confidence)
    features = [
        {
            "type": "Feature",
            "geometry": rec["geometry"],
            "properties": {
                "roof_id": rec["id"],
                "run_id": rec["run_id"],
                "image_file": rec["image_filename"],
                "area_m2": rec["area_m2"],
                "area_ha": rec["area_ha"],
                "area_aoi": rec["area_in_aoi_m2"] if rec["area_in_aoi_m2"] is not None else rec["area_m2"],
                "perim_m": rec["perimeter_m"],
                "confidence": rec["confidence"],
                "source": rec["source"],
                "status": rec["review_status"],
                "lat": rec["centroid_lat"],
                "lon": rec["centroid_lon"],
                "aoi_name": rec["aoi_name"] or "",
            },
        }
        for rec in records
    ]

    with tempfile.TemporaryDirectory(prefix="georoof_gpkg_") as tmpdir:
        tmp = Path(tmpdir)
        roofs_json = tmp / "telhados.geojson"
        gpkg_path = tmp / "export.gpkg"
        roofs_json.write_text(
            json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=False),
            encoding="utf-8",
        )
        _run_ogr2ogr(
            [
                "ogr2ogr",
                "-f",
                "GPKG",
                "-a_srs",
                "EPSG:4326",
                "-nln",
                "telhados",
                "-nlt",
                "POLYGON",
                str(gpkg_path),
                str(roofs_json),
            ]
        )

        if aoi is not None:
            aoi_json = tmp / "aoi.geojson"
            aoi_fc = {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": to_shape(aoi.geometry).__geo_interface__,
                        "properties": {
                            "aoi_id": str(aoi.id),
                            "name": aoi.name,
                            "category": aoi.category,
                            "area_m2": round(float(aoi.area_m2), 2),
                            "area_ha": round(float(aoi.area_m2) / 10000.0, 4),
                        },
                    }
                ],
            }
            aoi_json.write_text(json.dumps(aoi_fc, ensure_ascii=False), encoding="utf-8")
            _run_ogr2ogr(
                [
                    "ogr2ogr",
                    "-f",
                    "GPKG",
                    "-update",
                    "-a_srs",
                    "EPSG:4326",
                    "-nln",
                    "aoi",
                    "-nlt",
                    "MULTIPOLYGON",
                    str(gpkg_path),
                    str(aoi_json),
                ]
            )

        raw = gpkg_path.read_bytes()

    filename = f"{_make_base_filename(image, run, aoi)}.gpkg"
    return raw, filename, "application/geopackage+sqlite3"


def build_shapefile_zip_export(
    db: Session,
    run: DetectionRun,
    image: ImageAsset,
    aoi: AreaOfInterest | None = None,
    include_rejected: bool = False,
    min_confidence: float | None = None,
) -> tuple[bytes, str, str]:
    records = query_export_roofs(db, run, image, aoi, include_rejected, min_confidence)
    # Os nomes das colunas DBF de Shapefile são limitados a 10 caracteres ASCII
    features = [
        {
            "type": "Feature",
            "geometry": rec["geometry"],
            "properties": {
                "roof_id": rec["id"][:36],
                "area_m2": rec["area_m2"],
                "area_ha": rec["area_ha"],
                "perim_m": rec["perimeter_m"],
                "conf": rec["confidence"],
                "source": rec["source"],
                "status": rec["review_status"],
                "lat": rec["centroid_lat"],
                "lon": rec["centroid_lon"],
            },
        }
        for rec in records
    ]

    base_name = _make_base_filename(image, run, aoi)
    with tempfile.TemporaryDirectory(prefix="georoof_shp_") as tmpdir:
        tmp = Path(tmpdir)
        roofs_json = tmp / "telhados.geojson"
        shp_dir = tmp / "shp"
        shp_dir.mkdir()
        shp_path = shp_dir / "telhados.shp"
        roofs_json.write_text(
            json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=False),
            encoding="utf-8",
        )
        _run_ogr2ogr(
            [
                "ogr2ogr",
                "-f",
                "ESRI Shapefile",
                "-lco",
                "ENCODING=UTF-8",
                "-a_srs",
                "EPSG:4326",
                "-nlt",
                "POLYGON",
                str(shp_path),
                str(roofs_json),
            ]
        )

        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for file_path in sorted(shp_dir.iterdir()):
                if file_path.is_file():
                    zf.write(file_path, arcname=file_path.name)
        raw = zip_buf.getvalue()

    filename = f"{base_name}_shapefile.zip"
    return raw, filename, "application/zip"


def _fmt_br(value: float, decimals: int = 2) -> str:
    formatted = f"{value:,.{decimals}f}"
    return formatted.replace(",", "X").replace(".", ",").replace("X", ".")


def _build_distribution_chart(buckets: list[dict]) -> Drawing:
    width = 170 * mm
    bar_h = 8 * mm
    gap = 4.5 * mm
    top_pad = 4 * mm
    height = top_pad + len(buckets) * (bar_h + gap) + 4 * mm

    drawing = Drawing(width, height)
    max_count = max((b["count"] for b in buckets), default=1) or 1
    label_x = 0
    bar_x = 34 * mm
    max_bar_w = 90 * mm

    bar_colors = [
        colors.HexColor("#0ea5e9"),
        colors.HexColor("#168d68"),
        colors.HexColor("#10b981"),
        colors.HexColor("#d97706"),
        colors.HexColor("#7c3aed"),
    ]

    for idx, bucket in enumerate(buckets):
        y = height - top_pad - (idx + 1) * bar_h - idx * gap
        drawing.add(
            String(
                label_x,
                y + 2.2 * mm,
                bucket["label"],
                fontName="Helvetica-Bold",
                fontSize=8.5,
                fillColor=colors.HexColor("#243942"),
            )
        )
        # Acompanhameto de segundo plano 
        drawing.add(
            Rect(
                bar_x,
                y + 0.5 * mm,
                max_bar_w,
                bar_h - 1.5 * mm,
                rx=2,
                ry=2,
                fillColor=colors.HexColor("#edf3f5"),
                strokeColor=None,
            )
        )
        fill_w = max_bar_w * (bucket["count"] / max_count) if bucket["count"] > 0 else 0
        if fill_w > 0:
            drawing.add(
                Rect(
                    bar_x,
                    y + 0.5 * mm,
                    max(fill_w, 2.5),
                    bar_h - 1.5 * mm,
                    rx=2,
                    ry=2,
                    fillColor=bar_colors[idx % len(bar_colors)],
                    strokeColor=None,
                )
            )
        summary_text = (
            f"{bucket['count']} ({_fmt_br(bucket['percentage'], 1)}%) · "
            f"{_fmt_br(bucket['total_area_m2'], 1)} m²"
        )
        drawing.add(
            String(
                bar_x + max_bar_w + 3 * mm,
                y + 2.2 * mm,
                summary_text,
                fontName="Helvetica",
                fontSize=8,
                fillColor=colors.HexColor("#445a63"),
            )
        )

    return drawing


def build_pdf_report(
    db: Session,
    run: DetectionRun,
    image: ImageAsset,
    project: Project,
    aoi: AreaOfInterest | None = None,
    include_rejected: bool = False,
    min_confidence: float | None = None,
) -> tuple[bytes, str, str]:
    summary = compute_detection_summary(
        db=db,
        run=run,
        image=image,
        aoi=aoi,
        include_rejected=include_rejected,
        min_confidence=min_confidence,
    )
    records = query_export_roofs(db, run, image, aoi, include_rejected, min_confidence)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"Relatório Executivo GeoRoof AI - {project.name}",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "GeoTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=16,
        textColor=colors.white,
        spaceAfter=2,
    )
    subtitle_style = ParagraphStyle(
        "GeoSubtitle",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        textColor=colors.HexColor("#cbe6dd"),
    )
    section_style = ParagraphStyle(
        "GeoSection",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=11,
        textColor=colors.HexColor("#102a36"),
        spaceBefore=10,
        spaceAfter=5,
    )
    body_style = ParagraphStyle(
        "GeoBody",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        textColor=colors.HexColor("#354b54"),
        leading=12,
    )
    kpi_label_style = ParagraphStyle(
        "KpiLabel",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=7.2,
        textColor=colors.HexColor("#688089"),
    )
    kpi_val_style = ParagraphStyle(
        "KpiVal",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=13,
        textColor=colors.HexColor("#102a36"),
    )
    kpi_sub_style = ParagraphStyle(
        "KpiSub",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=7.5,
        textColor=colors.HexColor("#546e77"),
    )

    story: list[Any] = []
    now_str = datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC")
    loc_label = " / ".join(p for p in [project.municipality, project.state] if p) or "Localidade não informada"

    # banner do cabeçalho
    header_tbl = Table(
        [
            [
                Paragraph("GeoRoof AI — Relatório de Área Construída", title_style),
                Paragraph(f"Emitido em<br/>{now_str}", subtitle_style),
            ],
            [
                Paragraph(f"Projeto: <b>{project.name}</b> · {loc_label}", subtitle_style),
                Paragraph("Versão 0.5.0", subtitle_style),
            ],
        ],
        colWidths=[132 * mm, 42 * mm],
    )
    header_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#102a36")),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, 0), 10),
                ("BOTTOMPADDING", (0, 1), (-1, 1), 10),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (1, 0), (1, -1), "RIGHT"),
            ]
        )
    )
    story.append(header_tbl)
    story.append(Spacer(1, 5 * mm))

    # linha de cards KPI
    occ_title = "TAXA DE OCUPAÇÃO (AOI)" if aoi else "ÁREA MEDIANA / MÁXIMA"
    occ_val = (
        f"{_fmt_br(summary['occupation_rate_pct'] or 0.0, 2)}%"
        if aoi
        else f"{_fmt_br(summary['median_area_m2'], 1)} m²"
    )
    occ_sub = (
        f"AOI: {_fmt_br(summary['aoi_area_m2'] or 0.0, 1)} m² ({_fmt_br(summary['aoi_area_ha'] or 0.0, 3)} ha)"
        if aoi
        else f"Máx: {_fmt_br(summary['max_area_m2'], 1)} m²"
    )

    kpi_cells = [
        [
            Paragraph("TOTAL DE EDIFICAÇÕES", kpi_label_style),
            Paragraph("ÁREA CONSTRUÍDA TOTAL", kpi_label_style),
            Paragraph("ÁREA MÉDIA POR TELHADO", kpi_label_style),
            Paragraph(occ_title, kpi_label_style),
        ],
        [
            Paragraph(f"{summary['total_roofs']}", kpi_val_style),
            Paragraph(f"{_fmt_br(summary['total_area_m2'], 1)} m²", kpi_val_style),
            Paragraph(f"{_fmt_br(summary['mean_area_m2'], 1)} m²", kpi_val_style),
            Paragraph(occ_val, kpi_val_style),
        ],
        [
            Paragraph(
                f"Aprov.: {summary['approved_roofs']} · Edit.: {summary['edited_roofs']} · Rej.: {summary['rejected_roofs']}",
                kpi_sub_style,
            ),
            Paragraph(f"{_fmt_br(summary['total_area_ha'], 4)} hectares", kpi_sub_style),
            Paragraph(
                f"Mín: {_fmt_br(summary['min_area_m2'], 1)} m² · Perím.: {_fmt_br(summary['total_perimeter_m'], 0)} m",
                kpi_sub_style,
            ),
            Paragraph(occ_sub, kpi_sub_style),
        ],
    ]
    kpi_tbl = Table(kpi_cells, colWidths=[43.5 * mm] * 4)
    kpi_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f4f8f9")),
                ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#d6e2e6")),
                ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#e4ecef")),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, 0), 6),
                ("BOTTOMPADDING", (0, 2), (-1, 2), 6),
            ]
        )
    )
    story.append(kpi_tbl)
    story.append(Spacer(1, 4 * mm))

    # Imagem & Detecção metadata
    story.append(Paragraph("1. Metadados da Imagem e Execução de IA", section_style))
    acq_str = image.acquisition_date.strftime("%d/%m/%Y") if image.acquisition_date else "Não informada"
    gsd_str = f"{image.resolution_meters_approx:.3f} m/px" if image.resolution_meters_approx else "N/D"
    scope_str = (
        f"Recorte AOI: {aoi.name} ({CATEGORY_LABELS_PT.get(aoi.category, aoi.category)})"
        if aoi
        else "Imagem inteira (todos os telhados ativos)"
    )
    meta_rows = [
        ["Arquivo GeoTIFF", image.original_filename, "Sistema de Coordenadas (CRS)", image.crs],
        ["Dimensões", f"{image.width} × {image.height} px ({image.band_count} bandas)", "Resolução Espacial (GSD)", gsd_str],
        ["Data de Aquisição", acq_str, "Modelo de IA", f"{run.model_name} ({run.model_version})"],
        ["Escopo da Análise", scope_str, "Polígonos Rejeitados", "Incluídos" if include_rejected else "Excluídos"],
    ]
    meta_tbl = Table(meta_rows, colWidths=[34 * mm, 53 * mm, 38 * mm, 49 * mm])
    meta_tbl.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
                ("FONTNAME", (1, 0), (1, -1), "Helvetica"),
                ("FONTNAME", (3, 0), (3, -1), "Helvetica"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("TEXTCOLOR", (0, 0), (0, -1), colors.HexColor("#526a73")),
                ("TEXTCOLOR", (2, 0), (2, -1), colors.HexColor("#526a73")),
                ("TEXTCOLOR", (1, 0), (1, -1), colors.HexColor("#172b33")),
                ("TEXTCOLOR", (3, 0), (3, -1), colors.HexColor("#172b33")),
                ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                ("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.white, colors.HexColor("#f9fbfc")]),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#dfe7ea")),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(meta_tbl)

    # Gráfico de distribuição
    story.append(Paragraph("2. Distribuição de Edificações por Faixa de Área", section_style))
    story.append(_build_distribution_chart(summary["area_distribution"]))
    story.append(Spacer(1, 2 * mm))

    # Tabela de detalhamento de AOI (se houver AOIs no projeto)
    if summary["aoi_breakdown"]:
        story.append(Paragraph("3. Resumo por Área de Interesse (AOI)", section_style))
        aoi_table_data = [
            ["Área de Interesse", "Categoria", "Área AOI (ha)", "Edificações", "Área Construída (m²)", "Ocupação (%)"]
        ]
        for item in summary["aoi_breakdown"]:
            aoi_table_data.append(
                [
                    item["aoi_name"][:32],
                    CATEGORY_LABELS_PT.get(item["category"], item["category"]),
                    _fmt_br(item["aoi_area_ha"], 3),
                    str(item["roof_count"]),
                    _fmt_br(item["built_area_m2"], 1),
                    f"{_fmt_br(item['occupation_rate_pct'], 2)}%",
                ]
            )
        aoi_tbl = Table(aoi_table_data, colWidths=[48 * mm, 26 * mm, 24 * mm, 22 * mm, 32 * mm, 22 * mm])
        aoi_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#168d68")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f5faf8")]),
                    ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#dce6e3")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(aoi_tbl)

    # Top 15 buildings table
    section_num = 4 if summary["aoi_breakdown"] else 3
    story.append(Paragraph(f"{section_num}. Maiores Edificações Identificadas (Top 15)", section_style))
    if records:
        top_data = [["ID", "Área (m²)", "Perímetro (m)", "Confiança", "Origem", "Status", "Centróide (Lat, Lon)"]]
        for rec in records[:15]:
            conf_str = f"{rec['confidence'] * 100:.0f}%" if rec["confidence"] is not None else "—"
            coords_str = (
                f"{rec['centroid_lat']:.5f}, {rec['centroid_lon']:.5f}"
                if rec["centroid_lat"] is not None and rec["centroid_lon"] is not None
                else "—"
            )
            top_data.append(
                [
                    rec["id"][:8],
                    _fmt_br(rec["area_m2"], 1),
                    _fmt_br(rec["perimeter_m"], 1),
                    conf_str,
                    SOURCE_LABELS_PT.get(rec["source"], rec["source"]),
                    STATUS_LABELS_PT.get(rec["review_status"], rec["review_status"]),
                    coords_str,
                ]
            )
        top_tbl = Table(top_data, colWidths=[19 * mm, 24 * mm, 24 * mm, 19 * mm, 18 * mm, 24 * mm, 46 * mm])
        top_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#102a36")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
                    ("FONTSIZE", (0, 0), (-1, -1), 7.8),
                    ("ALIGN", (1, 1), (3, -1), "RIGHT"),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fbfc")]),
                    ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#dfe7ea")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
                ]
            )
        )
        story.append(top_tbl)
    else:
        story.append(Paragraph("Nenhuma edificação encontrada no escopo selecionado.", body_style))

    story.append(Spacer(1, 6 * mm))
    story.append(
        Paragraph(
            "<b>Nota metodológica:</b> Todas as geometrias são armazenadas em WGS84 (EPSG:4326) no PostGIS. "
            "Áreas e perímetros são calculados em projeção métrica UTM compatível com a imagem ou via geodésica "
            "elipsoidal WGS84 (ST_Area(geometry::geography)), com interseção espacial exata (ST_Intersection) para AOIs.",
            body_style,
        )
    )

    doc.build(story)
    filename = f"{_make_base_filename(image, run, aoi)}_relatorio.pdf"
    return buf.getvalue(), filename, "application/pdf"
