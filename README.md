# GeoRoof AI — MVP 0.2
.
Primeiro módulo funcional: gestão de projetos e ingestão de imagens GeoTIFF georreferenciadas.

## O que está implementado
- API FastAPI com documentação Swagger.
- Cadastro/listagem de projetos territoriais.
- Upload de GeoTIFF (`.tif`/`.tiff`).
- Validação de raster, CRS e georreferenciamento.
- Extração de dimensões, bandas, resolução, bounds e footprint.
- Persistência em PostgreSQL + PostGIS.
- Armazenamento persistente dos arquivos em `./storage`.
- Interface React + TypeScript para criar projetos, enviar imagens e consultar metadados.
- Mapa Leaflet com footprint da imagem.
- Docker Compose para subir a aplicação.

## Requisitos
- Docker Desktop ou Docker Engine + Docker Compose.
- Arquivo GeoTIFF georreferenciado para testar o upload.

## Como executar

1. Copie `.env.example` para `.env`:
   ```bash
   cp .env.example .env
   ```
2. Suba os serviços:
   ```bash
   docker compose up --build
   ```
3. Acesse:
   - Frontend: http://localhost:5173
   - API: http://localhost:8000
   - Swagger: http://localhost:8000/docs
   - Health check: http://localhost:8000/api/health

Para encerrar:
```bash
docker compose down
```

Para apagar também o banco (ATENÇÃO: remove os dados):
```bash
docker compose down -v
```

## Primeiro fluxo de uso
1. Abra o frontend.
2. Crie um projeto (ex.: "Bairro Centro — piloto").
3. Selecione o projeto.
4. Envie um GeoTIFF `.tif` ou `.tiff`.
5. Consulte resolução, CRS, dimensões, bandas e footprint.
6. O footprint será exibido no mapa.

## Endpoints principais
- `GET /api/health`
- `GET /api/projects`
- `POST /api/projects`
- `GET /api/projects/{project_id}`
- `GET /api/images`
- `POST /api/images/upload` (multipart: `file`, `project_id`)
- `GET /api/images/{image_id}`
- `GET /api/images/{image_id}/download`

## Estrutura
```text
georoof-ai/
├── backend/
│   └── app/
│       ├── api/
│       ├── core/
│       ├── db/
│       ├── models/
│       ├── schemas/
│       └── services/
├── frontend/
├── database/
├── storage/
├── docker-compose.yml
└── .env.example
```
## Cálculo de Área Construída, AOIs, Dashboard e Exportações (Etapa D5)
Precisão métrica no PostGIS: cálculo de area_m2e perimeter_mutilização da projeção métrica (SRID UTM) da imagem quando compatível com a área de uso, com fallback elipsoidal WGS84 ( ST_Area(geometry::geography)).
Áreas de interesse ( aois): tabela PostGIS ( MULTIPOLYGON SRID 4326com índice GIST) para bairros, quadras, lotes ou setores censitários — criação por desenho no mapa ou importação de GeoJSON ( .geojson/ .json) e GeoPackage ( .gpkg, com reprojeção automática via GDAL).
Aba "Análises e Área Construída": cartões de KPI (total de edificações, área total em m² e hectares, área média/mediana/mínima/máxima, % taxa de ocupação na AOI via ST_Intersection/ ST_Union), gráficos de distribuição por faixas de tamanho ( <50, 50–100, 100–200, 200–500, >500 m²), status de curadaria e construções por projeto.
Exportações prontas para SIG, Excel e gestão:
GeoJSON ( .geojson)
GeoPackage ( .gpkgcom camadas telhadose aoi, pronto para QGIS)
Shapefile ( .zipcom .shp, .shx, .dbf, .prj, .cpg)
CSV (UTF-8 BOM compatível com Microsoft Excel)
Relatório Executivo PDF ( reportlab) com KPIs, metadados de imagem/modelo, gráficos de distribuição, resumo por AOI e Top 15 maiores edificações.

## Observações técnicas
- O upload aceita GeoTIFF georreferenciado com CRS definido. TIFF comum, JPEG ou PNG ainda não são aceitos como fonte geoespacial.
- A aplicação registra a extensão espacial da imagem em EPSG:4326 para exibição no mapa. A resolução nativa é preservada nos metadados.
- A resolução em metros é uma aproximação derivada da transformação do raster. Para imagens em CRS geográfico (graus), a resolução é informada em graus e não é convertida indevidamente para metros.
- O footprint representa a extensão retangular do raster, não o limite de uma área urbana nem os telhados.
- Este MVP ainda não executa detecção de telhados, cálculo de área construída ou detecção de mudanças. Esses serão módulos posteriores.
- Não exponha a porta do PostgreSQL à internet em produção. Configure HTTPS, autenticação, autorização, limites de upload, backup e política de retenção antes de disponibilizar publicamente.
