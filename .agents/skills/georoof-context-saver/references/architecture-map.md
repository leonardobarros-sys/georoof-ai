# Mapa Resumido da Arquitetura — GeoRoof AI

> Atualize este mapa quando novos módulos forem criados (ex.: `tile_service.py` na Etapa D2, `workers` na D3).

## Estrutura Principal (v0.1.5 — Etapa D1 concluída)
- `docker-compose.yml` — 3 serviços (`postgis/postgis:16-3.4`, `backend` FastAPI :8000, `frontend` Vite :5173), volume `./storage`.
- `database/init.sql` — Extensões `postgis` e `pgcrypto`.
- `backend/alembic.ini`, `backend/alembic/` — Migrações versionadas Alembic + GeoAlchemy2 (`0001_initial_schema.py`).
- `backend/app/main.py` — Entrypoint FastAPI (executa `alembic upgrade head` no startup).
- `backend/app/models/models.py` — Modelos `Project` e `ImageAsset` (`BigInteger` em `file_size_bytes`, UTC timezone-aware, `dtype`, `nodata_value`, `is_cog`, `resolution_meters_approx`).
- `backend/app/schemas/schemas.py` — Schemas Pydantic (`ProjectCreate`, `ProjectUpdate`, `ProjectOut`, `ImageUpdate`, `ImageOut`).
- `backend/app/services/raster_service.py` — Inspeção de GeoTIFF (`GTiff`, CRS, bounds `EPSG:4326`, `dtype`, `nodata_value`, `is_cog`, `resolution_meters_approx`).
- `backend/app/api/routes.py` — Rotas FastAPI com `response_model` explícito e limpeza de arquivos em `./storage`.
- `frontend/src/services/api.ts` — Cliente HTTP tipado usando `import.meta.env.VITE_API_URL`.
- `frontend/src/components/` — `Sidebar.tsx`, `ProjectSelector.tsx`, `MapView.tsx`, `ImageMetadataPanel.tsx`, `ImageLibraryTable.tsx`.
- `frontend/src/App.tsx`, `types.ts`, `styles.css` — Composição principal da interface React 18 + TypeScript + Vite 6 + `react-leaflet`.

## Endpoints Atuais (v0.1.5)
- `GET /api/health`
- `GET /api/projects`, `POST /api/projects`, `GET /api/projects/{project_id}`, `PATCH /api/projects/{project_id}`, `DELETE /api/projects/{project_id}`
- `GET /api/images`, `POST /api/images/upload` (aceita `acquisition_date`), `GET /api/images/{image_id}`, `PATCH /api/images/{image_id}`, `DELETE /api/images/{image_id}`, `GET /api/images/{image_id}/download`

## Índice Rápido do `ROADMAP.md`
- Protocolo e Baseline MVP 0.1.0: linhas 1–52
- Visão Geral das Etapas: linhas 54–78
- Etapa D1 (Concluída — Fundação, Alembic, CRUD, Modularização): linhas 82–114
- Etapa D2 (COG, Tiles XYZ, Camadas no Leaflet): linhas 116–140
- Etapa D3 (Redis, Worker, Fila de Jobs): linhas 142–164
- Etapa D4 (Detecção de Telhados com IA e Edição Vetorial): linhas 166–199
- Etapa D5 (Área Construída, AOIs, Exportações): linhas 201–230
- Etapa D6 (Detecção de Mudanças Temporais): linhas 232+
