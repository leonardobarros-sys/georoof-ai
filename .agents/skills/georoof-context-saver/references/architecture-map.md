# Mapa Resumido da Arquitetura — GeoRoof AI

> Atualize este mapa quando novos módulos forem criados (ex.: modularização do frontend na Etapa D1, `tile_service.py` na D2, `workers` na D3).

## Estrutura Principal
- `docker-compose.yml` — 3 serviços no MVP (`postgis/postgis:16-34`, `backend` FastAPI :8000, `frontend` Vite :5173), volume `./storage`.
- `database/init.sql` — Extensões `postgis`, `pgcrypto` e schema inicial (`projects`, `images`).
- `backend/app/main.py` — Entrypoint FastAPI.
- `backend/app/models/models.py` — Modelos SQLAlchemy + GeoAlchemy2 (`Project`, `ImageAsset`).
- `backend/app/services/raster_service.py` — Validação de GeoTIFF (`GTiff`, CRS obrigatório, reprojeção de bounds para `EPSG:4326`).
- `frontend/src/App.tsx`, `types.ts`, `styles.css` — Interface React 18 + TypeScript + Vite 6 + `react-leaflet`.
- `samples/` — GeoTIFFs de teste (não commitar arquivos grandes).
- `storage/` — Armazenamento local de rasters enviados e derivados (`derived/{image_id}/`).

## Endpoints Atuais (MVP 0.1.0)
- `GET /api/health`
- `GET /api/projects`, `POST /api/projects`, `GET /api/projects/{project_id}`
- `GET /api/images`, `POST /api/images/upload`, `GET /api/images/{image_id}`, `GET /api/images/{image_id}/download`

## Índice Rápido do `ROADMAP.md`
- Protocolo e Baseline MVP 0.1.0: linhas 1–52
- Visão Geral das Etapas: linhas 54–78
- Etapa D1 (Fundação, Alembic, CRUD, Modularização): linhas 82–114
- Etapa D2 (COG, Tiles XYZ, Camadas no Leaflet): linhas 116–140
- Etapa D3 (Redis, Worker, Fila de Jobs): linhas 142–164
- Etapa D4 (Detecção de Telhados com IA e Edição Vetorial): linhas 166–199
- Etapa D5 (Área Construída, AOIs, Exportações): linhas 201–230
- Etapa D6 (Detecção de Mudanças Temporais): linhas 232+
