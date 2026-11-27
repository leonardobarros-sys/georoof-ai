# Mapa Resumido da Arquitetura — GeoRoof AI

> Atualize este mapa quando novos módulos forem criados (ex.: `detection/` na Etapa D4, `aois` na D5).

## Estrutura Principal (v0.3.0 — Etapas D1, D2 e D3 concluídas)
- `docker-compose.yml` — 5 serviços (`postgis/postgis:16-3.4`, `redis:7-alpine`, `backend` FastAPI :8000, `worker` Celery, `frontend` Vite :5173), volume `./storage`.
- `database/init.sql` — Extensões `postgis` e `pgcrypto`.
- `backend/alembic/` — Migrações Alembic: `0001_initial_schema.py` (`projects`, `images`) e `0002_create_processing_jobs.py` (`processing_jobs`).
- `backend/app/main.py` — Entrypoint FastAPI v0.3.0 (executa `alembic upgrade head` e recuperação de jobs órfãos no startup).
- `backend/app/models/models.py` — Modelos `Project`, `ImageAsset` e `ProcessingJob`.
- `backend/app/schemas/schemas.py` — Schemas Pydantic (`Project*`, `Image*`, `TileJSONOut`, `ProcessingJobOut`).
- `backend/app/services/raster_service.py` — Inspeção de GeoTIFF (`GTiff`, CRS, bounds `EPSG:4326`, `dtype`, `nodata_value`, `is_cog`, `resolution_meters_approx`).
- `backend/app/services/tile_service.py` — COG visual (`visual_cog.tif`), *trimap* de remoção de fundo (`collar_mask.tif`), preview PNG 512px, TileJSON 3.0 e tiles XYZ 256×256 (`WarpedVRT` em `EPSG:3857` com `overview_level`).
- `backend/app/workers/` — `celery_app.py` (Celery 5.4 + Redis) e `tasks.py` (`run_cog_generation_job`, `recover_orphaned_jobs`, retries e timeouts).
- `backend/app/api/routes.py` — Rotas FastAPI de projetos, imagens, tiles/previews e fila de jobs.
- `frontend/src/services/api.ts` — Cliente HTTP tipado (`VITE_API_URL`) incluindo endpoints de jobs.
- `frontend/src/components/` — `Sidebar.tsx`, `ProjectSelector.tsx`, `ProcessingQueuePanel.tsx`, `MapView.tsx` (sobreposição GeoTIFF XYZ, sem fundo, rótulos Esri de ruas), `ImageMetadataPanel.tsx`, `ImageLibraryTable.tsx`.

## Endpoints Atuais (v0.3.0)
- `GET /api/health` (PostgreSQL + Redis)
- `GET/POST /api/projects`, `GET/PATCH/DELETE /api/projects/{project_id}`
- `GET /api/images`, `POST /api/images/upload` (enfileira COG assíncrono), `GET/PATCH/DELETE /api/images/{image_id}`, `GET /api/images/{image_id}/download`, `POST /api/images/{image_id}/prepare-cog`
- `GET /api/images/{image_id}/preview.png?trim_collar=true`
- `GET /api/images/{image_id}/tilejson.json`
- `GET /api/images/{image_id}/tiles/{z}/{x}/{y}.png?trim_collar=true`
- `GET /api/jobs`, `GET /api/jobs/{job_id}`, `POST /api/jobs/{job_id}/cancel`

## Índice Rápido do `ROADMAP.md`
- Protocolo e Baseline MVP 0.1.0: linhas 1–52
- Visão Geral das Etapas: linhas 54–78
- Etapa D1 (Concluída — Fundação, Alembic, CRUD, Modularização): linhas 82–114
- Etapa D2 (Concluída — COG, Tiles XYZ, Camadas, Recorte de Fundo, Ruas): linhas 116–140
- Etapa D3 (Concluída — Redis, Worker Celery, Fila de Jobs): linhas 142–164
- Etapa D4 (Próxima — Detecção de Telhados com IA e Edição Vetorial): linhas 166–199
- Etapa D5 (Área Construída, AOIs, Exportações): linhas 201–230
- Etapa D6 (Detecção de Mudanças Temporais): linhas 232+
