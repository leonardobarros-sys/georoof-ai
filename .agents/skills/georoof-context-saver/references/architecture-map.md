# Mapa Resumido da Arquitetura — GeoRoof AI

> Atualize este mapa quando novos módulos forem criados (ex.: `change_detection` na D6).

## Estrutura Principal (v0.5.0 — Etapas D1, D2, D3, D4 e D5 concluídas)
- `docker-compose.yml` — 5 serviços (`postgis/postgis:16-3.4`, `redis:7-alpine`, `backend` FastAPI :8000, `worker` Celery com PyTorch CPU/CUDA + ONNX Runtime + Ultralytics YOLOv8, `frontend` Vite :5173), volume `./storage` (inclui `/app/storage/models/`).
- `database/init.sql` — Extensões `postgis` e `pgcrypto`.
- `backend/alembic/` — Migrações Alembic: `0001_initial_schema.py` (`projects`, `images`), `0002_create_processing_jobs.py` (`processing_jobs`), `0003_create_detection_tables.py` (`detection_runs`, `roof_polygons` + índice `GIST`), `0004_create_aois_table.py` (`aois` `MULTIPOLYGON SRID 4326` + índice `GIST`).
- `backend/app/main.py` — Entrypoint FastAPI v0.5.0 (executa `alembic upgrade head` e recuperação de jobs órfãos no startup).
- `backend/app/models/models.py` — Modelos `Project`, `ImageAsset`, `ProcessingJob`, `DetectionRun`, `RoofPolygon`, `AreaOfInterest`.
- `backend/app/schemas/schemas.py` — Schemas Pydantic (`Project*`, `Image*`, `TileJSONOut`, `ProcessingJobOut`, `DetectionRun*`, `RoofPolygon*`, `RoofFeature*`, `Aoi*`, `AreaBucketOut`, `AoiBreakdownItemOut`, `DetectionSummaryOut`, `ProjectAnalyticsOut`).
- `backend/app/services/raster_service.py` — Inspeção de GeoTIFF (`GTiff`, CRS, bounds `EPSG:4326`, `dtype`, `nodata_value`, `is_cog`, `resolution_meters_approx`).
- `backend/app/services/tile_service.py` — COG visual (`visual_cog.tif`), *trimap* de remoção de fundo (`collar_mask.tif`), preview PNG 512px, TileJSON 3.0 e tiles XYZ 256×256 (`WarpedVRT` em `EPSG:3857` com `overview_level`).
- `backend/app/services/detection/` — Camada de detecção de telhados por IA (`v0.4.3`): `base.py`, `profiles.py` (`fast` / `balanced` / `high_precision`), `semantic_onnx_detector.py` (`SemanticOnnxRoofDetector` U-Net++ ResNet34 brasileiro em `onnxruntime`), `yolo_detector.py` (YOLOv8s/m + `MobileSAM`), `factory.py`, `pipeline.py` (pré-validação GSD, fusão suave 2D de Hann sem costuras, filtro ExG, regularização ortogonal 90°, métricas geodésicas WGS84).
- `backend/app/services/analytics_service.py` — Cálculo métrico/geodésico PostGIS (`compute_metric_area_and_perimeter` via UTM da imagem ou `ST_Area(geometry::geography)`), parsing/reprojeção de uploads de AOI (`.geojson`/`.gpkg`), `compute_detection_summary` (métricas por execução e recorte AOI com `ST_Intersection`/`ST_Union`) e `compute_project_analytics` (consolidação por projeto e por AOI).
- `backend/app/services/export_service.py` — Exportação de telhados em `GeoJSON`, `CSV` (UTF-8 BOM para Excel), `GeoPackage (.gpkg)` e `Shapefile (.zip)` via `ogr2ogr`, e geração de relatório executivo `PDF` via `reportlab`.
- `training/` — Pipeline isolado de treinamento GPU (`PyTorch 2.7.1 + CUDA 12.8`, Blackwell RTX 5060): `download_datasets.py` (`BSB-Aerial-Dataset` Brasil), `export_postgis_dataset.py`, `train_semantic.py` (`U-Net++ ResNet34` + exportação ONNX).
- `backend/app/workers/` — `celery_app.py` (Celery 5.4 + Redis) e `tasks.py` (`run_cog_generation_job`, `run_roof_detection_job`, `recover_orphaned_jobs`, retries e timeouts).
- `backend/app/api/routes.py` — Rotas FastAPI de projetos, imagens, tiles/previews, fila de jobs, detecção/edição vetorial, AOIs, análises de área construída e exportações.
- `frontend/src/services/api.ts` — Cliente HTTP tipado (`VITE_API_URL`) cobrindo projetos, imagens, jobs, detecções, telhados, AOIs, analytics e URLs de exportação.
- `frontend/src/components/` — `Sidebar.tsx` (abas **Imagens e projetos** e **Análises e Área Construída**), `ProjectSelector.tsx`, `ProcessingQueuePanel.tsx`, `MapView.tsx` (sobreposição GeoTIFF XYZ, sem fundo, rótulos Esri, AOIs persistidas + salvar AOI + filtro AOI, telhados e edição vetorial), `AoiDrawLayer.tsx`, `RoofEditorLayer.tsx`, `RoofDetectionModal.tsx`, `RoofInspectorPanel.tsx`, `AnalyticsDashboard.tsx` (KPIs, distribuição por faixas, curadoria, gestão/importação de AOIs, consolidação do projeto e botões de exportação), `ImageMetadataPanel.tsx`, `ImageLibraryTable.tsx`.

## Endpoints Atuais (v0.5.0)
- `GET /api/health` (PostgreSQL + Redis)
- `GET/POST /api/projects`, `GET/PATCH/DELETE /api/projects/{project_id}`
- `GET /api/images`, `POST /api/images/upload`, `GET/PATCH/DELETE /api/images/{image_id}`, `GET /api/images/{image_id}/download`, `POST /api/images/{image_id}/prepare-cog`
- `GET /api/images/{image_id}/preview.png?trim_collar=true`, `GET /api/images/{image_id}/tilejson.json`, `GET /api/images/{image_id}/tiles/{z}/{x}/{y}.png?trim_collar=true`
- `POST /api/images/{image_id}/detect-roofs`, `GET /api/images/{image_id}/detections`
- `GET/POST /api/detections/{run_id}/roofs` (com suporte a `bbox`, `aoi_id`, `min_confidence`, `review_status`, `include_rejected`), `PATCH/DELETE /api/roofs/{roof_id}`
- `GET/POST /api/projects/{project_id}/aois` (JSON GeoJSON ou multipart `.geojson`/`.gpkg`), `POST /api/projects/{project_id}/aois/import`, `DELETE /api/aois/{aoi_id}`
- `GET /api/detections/{run_id}/summary` (`aoi_id`, `include_rejected`, `min_confidence`)
- `GET /api/projects/{project_id}/analytics` (`include_rejected`)
- `GET /api/detections/{run_id}/export?format=geojson|csv|gpkg|shp` (`aoi_id`, `include_rejected`, `min_confidence`)
- `GET /api/detections/{run_id}/report.pdf` (`aoi_id`, `include_rejected`, `min_confidence`)
- `GET /api/jobs`, `GET /api/jobs/{job_id}`, `POST /api/jobs/{job_id}/cancel`

## Índice Rápido do `ROADMAP.md`
- Protocolo e Baseline MVP 0.1.0: linhas 1–52
- Visão Geral das Etapas: linhas 54–78
- Etapa D1 (Concluída — Fundação, Alembic, CRUD, Modularização): linhas 82–114
- Etapa D2 (Concluída — COG, Tiles XYZ, Camadas, Recorte de Fundo, Ruas): linhas 116–140
- Etapa D3 (Concluída — Redis, Worker Celery, Fila de Jobs): linhas 142–164
- Etapa D4 (Concluída — Detecção de Telhados com IA e Edição Vetorial): linhas 166–199
- Etapa D5 (Concluída — Área Construída, AOIs, Dashboard e Exportações): linhas 201–230
- Etapa D6 (Próxima — Detecção de Mudanças Temporais): linhas 232+
