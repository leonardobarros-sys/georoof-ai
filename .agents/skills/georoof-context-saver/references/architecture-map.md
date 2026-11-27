# Mapa Resumido da Arquitetura — GeoRoof AI

> Atualize este mapa quando novos módulos forem criados (ex.: `aois` na D5, `change_detection` na D6).

## Estrutura Principal (v0.4.0 — Etapas D1, D2, D3 e D4 concluídas)
- `docker-compose.yml` — 5 serviços (`postgis/postgis:16-3.4`, `redis:7-alpine`, `backend` FastAPI :8000, `worker` Celery com PyTorch CPU/CUDA + Ultralytics YOLOv8, `frontend` Vite :5173), volume `./storage` (inclui `/app/storage/models/`).
- `database/init.sql` — Extensões `postgis` e `pgcrypto`.
- `backend/alembic/` — Migrações Alembic: `0001_initial_schema.py` (`projects`, `images`), `0002_create_processing_jobs.py` (`processing_jobs`), `0003_create_detection_tables.py` (`detection_runs`, `roof_polygons` + índice `GIST`).
- `backend/app/main.py` — Entrypoint FastAPI v0.4.0 (executa `alembic upgrade head` e recuperação de jobs órfãos no startup).
- `backend/app/models/models.py` — Modelos `Project`, `ImageAsset`, `ProcessingJob`, `DetectionRun`, `RoofPolygon`.
- `backend/app/schemas/schemas.py` — Schemas Pydantic (`Project*`, `Image*`, `TileJSONOut`, `ProcessingJobOut`, `DetectionRun*`, `RoofPolygon*`, `RoofFeature*`).
- `backend/app/services/raster_service.py` — Inspeção de GeoTIFF (`GTiff`, CRS, bounds `EPSG:4326`, `dtype`, `nodata_value`, `is_cog`, `resolution_meters_approx`).
- `backend/app/services/tile_service.py` — COG visual (`visual_cog.tif`), *trimap* de remoção de fundo (`collar_mask.tif`), preview PNG 512px, TileJSON 3.0 e tiles XYZ 256×256 (`WarpedVRT` em `EPSG:3857` com `overview_level`).
- `backend/app/services/detection/` — Camada de detecção de telhados por IA (`v0.4.3`): `base.py` (`RoofDetector`, `TileDetection`), `profiles.py` (`fast` / `balanced` / `high_precision`), `semantic_onnx_detector.py` (`SemanticOnnxRoofDetector` U-Net++ ResNet34 brasileiro em `onnxruntime` CPU/CUDA — padrão em `DETECTOR_ENGINE=auto` quando `georoof-semantic-v1.onnx` existe), `yolo_detector.py` (`YoloBuildingDetector` YOLOv8s/m `.pt`/`.onnx` + refinamento em lote `MobileSAM`), `factory.py` (`get_roof_detector`), `pipeline.py` (pré-validação GSD, fusão suave 2D de Hann sem costuras para modelos semânticos, multi-escala/NMS para YOLO, filtro anti-vegetação ExG, regularização ortogonal 90°, validação topológica e métricas geodésicas WGS84).
- `training/` — Pipeline isolado de treinamento GPU (`PyTorch 2.7.1 + CUDA 12.8`, Blackwell RTX 5060): `download_datasets.py` (`BSB-Aerial-Dataset` Brasil), `export_postgis_dataset.py` (exportação de telhados revisados do PostGIS), `train_semantic.py` (`U-Net++ ResNet34` `512×512` `bfloat16` + exportação automática para `./storage/models/georoof-semantic-v1.onnx`).
- `backend/app/workers/` — `celery_app.py` (Celery 5.4 + Redis) e `tasks.py` (`run_cog_generation_job`, `run_roof_detection_job`, `recover_orphaned_jobs`, retries e timeouts).
- `backend/app/api/routes.py` — Rotas FastAPI de projetos, imagens, tiles/previews, fila de jobs e detecção/edição vetorial de telhados.
- `frontend/src/services/api.ts` — Cliente HTTP tipado (`VITE_API_URL`) incluindo endpoints de jobs, detecções e CRUD vetorial de telhados.
- `frontend/src/components/` — `Sidebar.tsx`, `ProjectSelector.tsx`, `ProcessingQueuePanel.tsx`, `MapView.tsx` (sobreposição GeoTIFF XYZ, sem fundo, rótulos Esri de ruas, recorte AOI, camada de telhados e edição vetorial), `AoiDrawLayer.tsx` (desenho retângulo/polígono AOI), `RoofEditorLayer.tsx` (`@geoman-io/leaflet-geoman-free`), `RoofDetectionModal.tsx`, `RoofInspectorPanel.tsx`, `ImageMetadataPanel.tsx`, `ImageLibraryTable.tsx`.

## Endpoints Atuais (v0.4.0)
- `GET /api/health` (PostgreSQL + Redis)
- `GET/POST /api/projects`, `GET/PATCH/DELETE /api/projects/{project_id}`
- `GET /api/images`, `POST /api/images/upload` (enfileira COG assíncrono), `GET/PATCH/DELETE /api/images/{image_id}`, `GET /api/images/{image_id}/download`, `POST /api/images/{image_id}/prepare-cog`
- `GET /api/images/{image_id}/preview.png?trim_collar=true`
- `GET /api/images/{image_id}/tilejson.json`
- `GET /api/images/{image_id}/tiles/{z}/{x}/{y}.png?trim_collar=true`
- `POST /api/images/{image_id}/detect-roofs`, `GET /api/images/{image_id}/detections`
- `GET/POST /api/detections/{run_id}/roofs`, `PATCH/DELETE /api/roofs/{roof_id}`
- `GET /api/jobs`, `GET /api/jobs/{job_id}`, `POST /api/jobs/{job_id}/cancel`

## Índice Rápido do `ROADMAP.md`
- Protocolo e Baseline MVP 0.1.0: linhas 1–52
- Visão Geral das Etapas: linhas 54–78
- Etapa D1 (Concluída — Fundação, Alembic, CRUD, Modularização): linhas 82–114
- Etapa D2 (Concluída — COG, Tiles XYZ, Camadas, Recorte de Fundo, Ruas): linhas 116–140
- Etapa D3 (Concluída — Redis, Worker Celery, Fila de Jobs): linhas 142–164
- Etapa D4 (Concluída — Detecção de Telhados com IA e Edição Vetorial): linhas 166–199
- Etapa D5 (Próxima — Área Construída, AOIs, Exportações): linhas 201–230
- Etapa D6 (Detecção de Mudanças Temporais): linhas 232+
