# Mapa Resumido da Arquitetura — GeoRoof AI

> Atualize este mapa quando novos módulos forem criados (ex.: `workers` na Etapa D3, `detection/` na D4).

## Estrutura Principal (v0.2.0 — Etapas D1 e D2 concluídas)
- `docker-compose.yml` — 3 serviços (`postgis/postgis:16-3.4`, `backend` FastAPI :8000, `frontend` Vite :5173), volume `./storage`.
- `database/init.sql` — Extensões `postgis` e `pgcrypto`.
- `backend/alembic.ini`, `backend/alembic/` — Migrações versionadas Alembic + GeoAlchemy2 (`0001_initial_schema.py`).
- `backend/app/main.py` — Entrypoint FastAPI v0.2.0 (executa `alembic upgrade head` no startup).
- `backend/app/models/models.py` — Modelos `Project` e `ImageAsset` (`BigInteger` em `file_size_bytes`, UTC timezone-aware, `dtype`, `nodata_value`, `is_cog`, `resolution_meters_approx`).
- `backend/app/schemas/schemas.py` — Schemas Pydantic (`ProjectCreate`, `ProjectUpdate`, `ProjectOut`, `ImageUpdate`, `ImageOut`, `TileJSONOut`).
- `backend/app/services/raster_service.py` — Inspeção de GeoTIFF (`GTiff`, CRS, bounds `EPSG:4326`, `dtype`, `nodata_value`, `is_cog`, `resolution_meters_approx`).
- `backend/app/services/tile_service.py` — Geração de COG visual (`./storage/derived/{image_id}/visual_cog.tif`), preview PNG 512px, TileJSON 3.0 e tiles XYZ 256×256 (`WarpedVRT` em `EPSG:3857` com `overview_level`).
- `backend/app/api/routes.py` — Rotas FastAPI com `response_model` explícito, cache `ETag`/`Cache-Control` e limpeza de arquivos em `./storage`.
- `frontend/src/services/api.ts` — Cliente HTTP tipado usando `import.meta.env.VITE_API_URL`.
- `frontend/src/components/` — `Sidebar.tsx`, `ProjectSelector.tsx`, `MapView.tsx` (sobreposição GeoTIFF XYZ + controles de mapa), `ImageMetadataPanel.tsx` (com preview), `ImageLibraryTable.tsx` (com thumbnails).
- `frontend/src/App.tsx`, `types.ts`, `styles.css` — Interface React 18 + TypeScript + Vite 6 + `react-leaflet`.

## Endpoints Atuais (v0.2.0)
- `GET /api/health`
- `GET /api/projects`, `POST /api/projects`, `GET /api/projects/{project_id}`, `PATCH /api/projects/{project_id}`, `DELETE /api/projects/{project_id}`
- `GET /api/images`, `POST /api/images/upload` (aceita `acquisition_date`), `GET /api/images/{image_id}`, `PATCH /api/images/{image_id}`, `DELETE /api/images/{image_id}`, `GET /api/images/{image_id}/download`
- `GET /api/images/{image_id}/preview.png`
- `GET /api/images/{image_id}/tilejson.json`
- `GET /api/images/{image_id}/tiles/{z}/{x}/{y}.png`

## Índice Rápido do `ROADMAP.md`
- Protocolo e Baseline MVP 0.1.0: linhas 1–52
- Visão Geral das Etapas: linhas 54–78
- Etapa D1 (Concluída — Fundação, Alembic, CRUD, Modularização): linhas 82–114
- Etapa D2 (Concluída — COG, Tiles XYZ, Camadas no Leaflet): linhas 116–140
- Etapa D3 (Próxima — Redis, Worker, Fila de Jobs): linhas 142–164
- Etapa D4 (Detecção de Telhados com IA e Edição Vetorial): linhas 166–199
- Etapa D5 (Área Construída, AOIs, Exportações): linhas 201–230
- Etapa D6 (Detecção de Mudanças Temporais): linhas 232+
