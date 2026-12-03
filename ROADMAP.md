# GeoRoof AI — Roadmap de Desenvolvimento e Testes

> **Documento vivo (Source of Truth do projeto).**
> Este roadmap foi estruturado a partir do [README.md](./README.md) e da análise do código atual do **MVP 0.1.0** (`backend/`, `frontend/`, `database/`, `docker-compose.yml`).

---

## Protocolo Obrigatório para Agentes de IA

Todo agente que atuar neste repositório **DEVE** seguir este fluxo:

1. **Antes de iniciar qualquer tarefa:**
   - Leia este arquivo (`ROADMAP.md`) para identificar a etapa ativa e suas dependências.
   - Siga a ordem das etapas abaixo, salvo instrução explícita diferente do usuário.
   - Confira os **Critérios de Conclusão (Definition of Done)** da etapa antes de codificar.
2. **Durante a execução:**
   - Altere o status da etapa atual de `⬜ Pendente` para `🟡 Em andamento` na **Visão Geral** e no cabeçalho da etapa.
   - Preserve a integridade das etapas já concluídas e respeite as decisões técnicas existentes.
3. **Ao concluir qualquer subitem ou etapa:**
   - Marque os itens concluídos de `- [ ]` para `- [x]`.
   - Quando todos os itens e critérios de conclusão de uma etapa estiverem validados, atualize o status dela para `✅ Concluída`.
   - Registre obrigatoriamente uma nova linha na seção **[Registro de Progresso (Changelog)](#registro-de-progresso-changelog)** no final deste arquivo contendo: data, etapa, resumo objetivo do que foi feito, arquivos principais alterados e como foi validado.
   - Caso surjam novos débitos técnicos ou ajustes de escopo, adicione-os diretamente na etapa correspondente (não deixe decisões apenas no chat).

---

## Baseline Atual (MVP 0.1.0 — Já Implementado)

### O que já existe no repositório
- **Infraestrutura (`docker-compose.yml`):** 3 containers (`postgis/postgis:16-3.4`, `backend` FastAPI na porta `8000`, `frontend` React/Vite na porta `5173`), volume persistente para PostGIS e bind mount `./storage`.
- **Banco de dados (`database/init.sql`, `backend/app/models/models.py`):**
  - Extensões `postgis` e `pgcrypto`.
  - Tabela `projects` (`id`, `name`, `description`, `municipality`, `state`, `created_at`).
  - Tabela `images` (`id`, `project_id`, `original_filename`, `stored_filename`, `file_path`, `file_size_bytes`, `width`, `height`, `band_count`, `crs`, `bounds_native`, `resolution_x`, `resolution_y`, `resolution_unit`, `acquisition_date`, `footprint` `POLYGON SRID 4326`, `created_at`).
- **Backend (`backend/app/`):**
  - FastAPI + SQLAlchemy + GeoAlchemy2 + `rasterio` + `shapely` + GDAL (`libgdal-dev`, `gdal-bin`).
  - Endpoints: `GET /api/health`, `GET/POST /api/projects`, `GET /api/projects/{project_id}`, `GET /api/images`, `POST /api/images/upload`, `GET /api/images/{image_id}`, `GET /api/images/{image_id}/download`.
  - Validação básica de GeoTIFF em `backend/app/services/raster_service.py` (driver `GTiff`, CRS obrigatório, dimensões/bandas válidas, reprojeção de bounds para `EPSG:4326`, preservação de unidade nativa).
- **Frontend (`frontend/src/App.tsx`, `types.ts`, `styles.css`):**
  - React 18 + TypeScript + Vite 6 + Leaflet (`react-leaflet`).
  - Seleção/criação de projetos, upload de GeoTIFF, resumo estatístico, tabela de imagens, painel de metadados e mapa Leaflet exibindo apenas o mapa base OSM + polígono verde do *footprint*.

### Débitos técnicos e lacunas identificados no código atual
- Criação de tabelas via `Base.metadata.create_all()` no startup (`backend/app/main.py`) sem migrações versionadas (**Alembic**).
- `ImageAsset.file_size_bytes` usa `Integer` (32 bits, estoura acima de ~2 GB — deve migrar para `BigInteger`).
- Campo `acquisition_date` existe no modelo/schema, mas não é aceito no endpoint `POST /api/images/upload` nem no formulário do frontend.
- Ausência de endpoints `PATCH`/`DELETE` para projetos e imagens (e remoção do arquivo físico em `./storage`).
- `API = 'http://localhost:8000/api'` está fixo em `frontend/src/App.tsx` (deve usar `import.meta.env.VITE_API_URL`) e toda a interface está concentrada em um único arquivo `App.tsx`.
- Nenhum teste automatizado (backend, frontend ou E2E) implementado ainda.
- Não há visualização do raster no mapa, processamento assíncrono, detecção de telhados, cálculo de área construída, detecção de mudanças nem camada de segurança para produção.

---

## Visão Geral das Etapas

### Parte 1 — Desenvolvimento
| Etapa | Nome | Versão Alvo | Status |
| :--- | :--- | :--- | :--- |
| **MVP 0.1** | Ingestão de GeoTIFF, projetos e footprint no mapa | `0.1.0` | ✅ Concluída |
| **Etapa D1** | Fundação técnica, migrações, CRUD completo e modularização | `0.1.5` | ✅ Concluída |
| **Etapa D2** | Visualização do GeoTIFF no mapa (COG, tiles XYZ e camadas) | `0.2.0` | ✅ Concluída |
| **Etapa D3** | Processamento assíncrono (fila de jobs, workers e progresso) | `0.3.0` | ✅ Concluída |
| **Etapa D4** | Módulo de detecção de telhados com IA e edição vetorial | `0.4.0` | ✅ Concluída |
| **Etapa D5** | Cálculo de área construída, AOIs, dashboard e exportações | `0.5.0` | ✅ Concluída |
| **Etapa D6** | Detecção de mudanças temporais (T1 vs T2) | `0.6.0` | ⬜ Pendente |
| **Etapa D7** | Segurança, autenticação, storage escalável e produção | `1.0.0` | ⬜ Pendente |

### Parte 2 — Testes e Qualidade
| Etapa | Nome | Status |
| :--- | :--- | :--- |
| **Etapa T1** | Testes unitários (Backend e Frontend) | ⬜ Pendente |
| **Etapa T2** | Testes de integração (API, PostGIS, Storage e Workers) | ⬜ Pendente |
| **Etapa T3** | Testes de precisão geoespacial e avaliação da IA | ⬜ Pendente |
| **Etapa T4** | Testes End-to-End (E2E) na interface web | ⬜ Pendente |
| **Etapa T5** | Testes de performance, carga e ortomosaicos grandes | ⬜ Pendente |
| **Etapa T6** | Testes de segurança e pipeline de CI/CD | ⬜ Pendente |

---

# PARTE 1 — ETAPAS DE DESENVOLVIMENTO

## Etapa D1 — Fundação Técnica, Migrações, CRUD Completo e Modularização (`v0.1.5`)
**Status:** ✅ Concluída
**Objetivo:** Preparar a base arquitetural para evoluir o schema PostGIS com segurança, suportar arquivos grandes (>2 GB) e modularizar o frontend antes de adicionar os módulos de visualização e IA.

### Tarefas — Backend e Banco
- [x] Configurar **Alembic** em `backend/` (com suporte a GeoAlchemy2) e criar a migração inicial equivalente às tabelas `projects` e `images`, substituindo `Base.metadata.create_all()` em `backend/app/main.py`.
- [x] Alterar `ImageAsset.file_size_bytes` de `Integer` para `BigInteger` (suporte a ortomosaicos acima de 2 GB).
- [x] Substituir `datetime.utcnow` por timestamps *timezone-aware* (`datetime.now(timezone.utc)`) nos modelos.
- [x] Adicionar metadados extras no `ImageAsset` e `raster_service.py`: `dtype` (ex.: `uint8`, `uint16`), `nodata_value`, `is_cog` (boolean) e `resolution_meters_approx` (quando projetado em metros).
- [x] Aceitar `acquisition_date` (opcional) no `POST /api/images/upload` e permitir atualização via `PATCH /api/images/{image_id}`.
- [x] Implementar CRUD completo:
  - [x] `PATCH /api/projects/{project_id}` e `DELETE /api/projects/{project_id}` (removendo arquivos em `./storage` das imagens associadas).
  - [x] `DELETE /api/images/{image_id}` (removendo registro no banco e arquivo físico em `./storage`).
- [x] Usar `response_model=ImageOut` / `list[ImageOut]` explicitamente nas rotas de imagens para padronizar a documentação OpenAPI/Swagger.
- [x] Padronizar `.gitignore` (incluindo `samples/*.tif` ou arquivos raster locais grandes para evitar commits acidentais).

### Tarefas — Frontend
- [x] Substituir a URL fixa `http://localhost:8000/api` por variável de ambiente `import.meta.env.VITE_API_URL` (com fallback para `http://localhost:8000/api`) e documentar no `.env.example`.
- [x] Modularizar `frontend/src/App.tsx` em estrutura limpa:
  - `frontend/src/services/api.ts` (cliente HTTP tipado)
  - `frontend/src/components/Sidebar.tsx`
  - `frontend/src/components/ProjectSelector.tsx`
  - `frontend/src/components/MapView.tsx`
  - `frontend/src/components/ImageMetadataPanel.tsx`
  - `frontend/src/components/ImageLibraryTable.tsx`
- [x] Adicionar campo de **data da imagem (`acquisition_date`)** no fluxo de upload/edição e ações de **excluir projeto** e **excluir imagem** com confirmação.

### Critérios de Conclusão (DoD)
- Migrações Alembic aplicam do zero (`alembic upgrade head`) sem erros.
- Projetos e imagens podem ser criados, editados e removidos sem deixar arquivos órfãos em `./storage`.
- `npm run build` (`tsc -b && vite build`) passa sem erros de tipagem.

---

## Etapa D2 — Visualização do GeoTIFF no Mapa (`v0.2.0`)
**Status:** ✅ Concluída
**Objetivo:** Permitir que o usuário enxergue a própria imagem GeoTIFF (como ortomosaicos de drone de 3 cm/px) sobreposta ao mapa Leaflet com navegação fluida em qualquer nível de zoom.

### Tarefas — Backend
- [x] Criar serviço de preparação visual de raster (`backend/app/services/tile_service.py`):
  - [x] Gerar versão otimizada **COG (*Cloud Optimized GeoTIFF*)** com *overviews* (pirâmides) em `./storage/derived/{image_id}/` (usando GDAL/rasterio ou `rio-cogeo`), preservando o arquivo original intacto.
  - [x] Tratar automaticamente imagens 16-bit, multibanda (>3 bandas) e transparência de `nodata` (canal alpha) para renderização RGB limpa.
- [x] Criar endpoint de thumbnail/preview rápido: `GET /api/images/{image_id}/preview.png`.
- [x] Criar servidor de **tiles XYZ** dinâmicos: `GET /api/images/{image_id}/tiles/{z}/{x}/{y}.png` (usando `rio-tiler` ou `rasterio.warp.WarpedVRT` em `EPSG:3857`) com cabeçalhos de cache (`Cache-Control` / `ETag`) e resposta vazia/transparente (204 ou PNG transparente) fora do footprint.
- [x] Criar endpoint `GET /api/images/{image_id}/tilejson.json` retornando bounds, minzoom, maxzoom e URL template para o Leaflet.

### Tarefas — Frontend
- [x] Renderizar a imagem selecionada no Leaflet usando `TileLayer` apontando para `/api/images/{id}/tiles/{z}/{x}/{y}.png` (respeitando `bounds` e `maxNativeZoom` da imagem).
- [x] Adicionar controles de mapa:
  - [x] Seletor de **mapa base** (OpenStreetMap, Satélite ESRI/XYZ ou fundo neutro).
  - [x] Controle deslizante (**slider de opacidade**) do GeoTIFF (`0%` a `100%`).
  - [x] Alternância (toggle) para mostrar/ocultar **Footprint** e **Imagem Raster**.
  - [x] Botão "Centralizar na imagem" (*Fit Bounds*).
- [x] Exibir miniatura (*preview*) da imagem no painel de metadados e/ou na biblioteca de imagens.

### Critérios de Conclusão (DoD)
- Imagens pequenas (`~1 MB`, ex.: Sentinel-2) e grandes (`~140 MB+`, `38.094 x 28.614 px`, ex.: drone de Alcântara) carregam no mapa Leaflet com nitidez ao dar zoom até o nível dos telhados, sem travar a API ou o navegador.

---

## Etapa D3 — Processamento Assíncrono e Fila de Jobs (`v0.3.0`)
**Status:** ✅ Concluída
**Objetivo:** Desacoplar operações pesadas (geração de COG/overviews, inferência de IA, cálculo de mudanças) do ciclo HTTP da API, garantindo escalabilidade e acompanhamento de progresso.

### Tarefas — Infraestrutura e Backend
- [x] Adicionar **Redis** e um serviço **`worker`** (Celery ou Dramatiq/RQ) no `docker-compose.yml` compartilhando o volume `./storage` e acesso ao PostgreSQL.
- [x] Criar modelo `ProcessingJob` (`processing_jobs`) com migração Alembic:
  - `id`, `project_id`, `image_id`, `job_type` (`cog_generation`, `roof_detection`, `change_detection`, `export`), `status` (`queued`, `running`, `completed`, `failed`, `cancelled`), `progress` (`0-100`), `params` (`JSONB`), `result_summary` (`JSONB`), `error_message`, `created_at`, `started_at`, `finished_at`.
- [x] Migrar a geração de COG/overviews (Etapa D2) para rodar como job assíncrono logo após o upload.
- [x] Criar endpoints de acompanhamento:
  - [x] `GET /api/jobs` (filtrável por `project_id`, `image_id`, `status`)
  - [x] `GET /api/jobs/{job_id}`
  - [x] `POST /api/jobs/{job_id}/cancel` (quando aplicável)
- [x] Adicionar tratamento de retry, timeouts configuráveis e marcação automática de jobs órfãos em caso de queda do worker.

### Tarefas — Frontend
- [x] Criar indicador/painel de **Fila de Processamento** mostrando jobs ativos, barra de progresso percentual, status e histórico recente.
- [x] Atualizar automaticamente a lista de imagens/camadas quando um job concluir (via polling controlado ou SSE).

### Critérios de Conclusão (DoD)
- O upload de um ortomosaico grande retorna rapidamente sem timeout HTTP, gera o COG em segundo plano via worker e atualiza o status na interface em tempo real.

---

## Etapa D4 — Módulo de Detecção de Telhados com IA (`v0.4.0`)
**Status:** ✅ Concluída
**Objetivo:** Detectar automaticamente polígonos de telhados/edificações a partir de imagens georreferenciadas de alta resolução e permitir revisão humana no mapa.

### Tarefas — Arquitetura de IA e Geoprocessamento (Backend/Worker)
- [x] Criar camada de abstração `backend/app/services/detection/` com interface `RoofDetector` para permitir troca/evolução de modelos sem acoplar a API:
  - [x] Implementar motor inicial (ex.: **YOLO-Seg** / **Mask R-CNN** / **SAM / FastSAM** ou **SegFormer** para telhados/edificações), configurável via variável de ambiente (CPU padrão + suporte opcional a GPU CUDA).
- [x] Implementar pré-validação de elegibilidade da imagem antes da inferência:
  - [x] Verificar se a resolução espacial é compatível com detecção de telhados (ex.: alertar ou bloquear imagens grosseiras como `> 1.0 m/px`, recomendando `<= 0.30 m/px`).
- [x] Implementar pipeline de inferência em janela deslizante (*tiled inference*):
  - [x] Fatiar o raster em blocos (ex.: `1024x1024 px`) com sobreposição (*overlap* de `128 px`) lendo diretamente via janelas do `rasterio` (baixo uso de RAM).
  - [x] Converter máscaras em polígonos georreferenciados (`rasterio.features.shapes` + `shapely`).
  - [x] Resolver duplicatas e recortes nas bordas entre tiles (fusão/NMS espacial por IoU).
  - [x] Aplicar pós-processamento geométrico: filtro de área mínima (ex.: descartar ruídos `< 4 m²`), simplificação/regularização de contornos e validação topológica (`ST_MakeValid` / `buffer(0)`).
- [x] Criar tabelas PostGIS (com índice espacial GIST e migração Alembic):
  - `detection_runs` (`id`, `project_id`, `image_id`, `job_id`, `model_name`, `model_version`, `params`, `status`, `total_roofs`, `created_at`)
  - `roof_polygons` (`id`, `run_id`, `project_id`, `image_id`, `geometry` `POLYGON SRID 4326`, `confidence`, `area_m2`, `perimeter_m`, `source` (`ai` | `manual`), `review_status` (`unreviewed` | `approved` | `rejected` | `edited`), `properties` `JSONB`, `created_at`, `updated_at`).
- [x] Criar endpoints:
  - [x] `POST /api/images/{image_id}/detect-roofs` (dispara job assíncrono com parâmetros: threshold de confiança, área mínima, AOI opcional).
  - [x] `GET /api/images/{image_id}/detections` (lista execuções de detecção).
  - [x] `GET /api/detections/{run_id}/roofs` (retorna `FeatureCollection` GeoJSON, suportando filtro por `bbox` e `min_confidence`).
  - [x] `POST /api/detections/{run_id}/roofs` (adicionar polígono manual).
  - [x] `PATCH /api/roofs/{roof_id}` e `DELETE /api/roofs/{roof_id}` (aprovar, rejeitar, editar geometria e recalcular área).

### Tarefas — Frontend
- [x] Botão **"Detectar telhados"** na imagem selecionada (com modal de parâmetros básicos: confiança mínima e área mínima).
- [x] Exibir polígonos de telhados detectados sobre o GeoTIFF no mapa Leaflet, com estilização por nível de confiança / status de revisão.
- [x] Popup/painel lateral ao clicar em um telhado mostrando confiança, área (m²), perímetro (m) e botões rápidos (**Aprovar**, **Rejeitar**, **Excluir**).
- [x] Ferramenta básica de edição/desenho vetorial no mapa (ex.: `leaflet-geoman` ou `leaflet-draw`) para corrigir contornos ou cadastrar telhados perdidos pela IA.

### Critérios de Conclusão (DoD)
- Executar a detecção em uma área de teste de alta resolução (ex.: recorte de Alcântara ~3 cm/px) gera polígonos válidos no PostGIS, visíveis sobre os telhados corretos no mapa e editáveis pelo usuário.

---

## Etapa D5 — Cálculo de Área Construída, AOIs e Exportação (`v0.5.0`)
**Status:** ✅ Concluída
**Objetivo:** Transformar os polígonos detectados em métricas confiáveis de área construída (m² / ha) por projeto, imagem ou zona de interesse, com exportação para softwares SIG e relatórios.

### Tarefas — Backend e PostGIS
- [x] Garantir cálculo geodésico/métrico preciso no PostGIS:
  - [x] Calcular `area_m2` e `perimeter_m` usando projeção métrica adequada (SRID UTM da imagem quando métrico, ou `ST_Area(geometry::geography)` como fallback preciso em WGS84).
  - [x] Recalcular automaticamente `area_m2` e `perimeter_m` sempre que um polígono for criado ou editado manualmente.
- [x] Criar tabela de **Áreas de Interesse (`aois`)** (bairros, quadras, lotes ou setores censitários):
  - [x] `POST /api/projects/{project_id}/aois` (desenho GeoJSON ou upload de GeoJSON/GeoPackage).
  - [x] `GET /api/projects/{project_id}/aois` e `DELETE /api/aois/{aoi_id}`.
- [x] Criar endpoints de métricas e consolidação:
  - [x] `GET /api/detections/{run_id}/summary` (total de telhados, área construída total em m² e hectares, área média/mediana/mínima/máxima, distribuição por faixas de tamanho, % de taxa de ocupação quando vinculada a uma AOI).
  - [x] `GET /api/projects/{project_id}/analytics` (visão consolidada por projeto e por AOI usando interseção espacial `ST_Intersection` / `ST_Intersects`).
- [x] Criar endpoints de exportação:
  - [x] `GET /api/detections/{run_id}/export?format=geojson`
  - [x] `GET /api/detections/{run_id}/export?format=csv`
  - [x] `GET /api/detections/{run_id}/export?format=gpkg` (GeoPackage) / `shp` (Shapefile `.zip`)
  - [x] `GET /api/detections/{run_id}/report.pdf` (relatório executivo com metadados da imagem, estatísticas de área e resumo por AOI).

### Tarefas — Frontend
- [x] Criar nova aba/seção na sidebar: **Análises e Área Construída**.
- [x] Exibir cartões de KPI (total de edificações, área construída total em m²/ha, área média, % ocupação da AOI) e gráficos de distribuição de áreas.
- [x] Permitir desenhar ou importar uma **AOI** no mapa e filtrar métricas/telhados dentro dessa área.
- [x] Botões de exportação direta (**GeoJSON**, **GeoPackage**, **CSV**, **PDF**).

### Critérios de Conclusão (DoD)
- As áreas calculadas batem com geometrias de referência conhecidas (erro < 1%), os indicadores atualizam ao editar/rejeitar polígonos e os arquivos exportados abrem corretamente no QGIS e Excel.

---

## Etapa D6 — Detecção de Mudanças Temporais (`v0.6.0`)
**Status:** ⬜ Pendente
**Objetivo:** Comparar duas imagens de datas distintas (`T1` anterior vs. `T2` posterior) do mesmo projeto para identificar novas construções, ampliações e demolições.

### Tarefas — Backend e Worker
- [ ] Validar pré-requisitos da comparação:
  - [ ] Duas imagens do mesmo projeto com datas distintas (`acquisition_date`) e interseção espacial não vazia (`ST_Intersects`).
  - [ ] Calcular automaticamente a **zona de interseção comum** (`overlap_geometry = ST_Intersection(footprint_t1, footprint_t2)`) para evitar falsos positivos fora da área comum.
- [ ] Criar tabelas PostGIS (com migração Alembic):
  - `change_analyses` (`id`, `project_id`, `image_before_id`, `image_after_id`, `run_before_id`, `run_after_id`, `job_id`, `overlap_geometry`, `status`, `summary_metrics` `JSONB`, `created_at`)
  - `change_events` (`id`, `analysis_id`, `change_type` (`new_construction` | `expansion` | `demolition` | `reduction` | `unchanged`), `geometry_before`, `geometry_after`, `area_before_m2`, `area_after_m2`, `area_delta_m2`, `iou`, `confidence`, `review_status`, `notes`).
- [ ] Implementar algoritmo de comparação vetorial no worker:
  - [ ] Cruzar polígonos de `T1` e `T2` recortados pela zona comum via índice espacial.
  - [ ] Classificar por sobreposição (IoU) e variação percentual/absoluta de área (limiares configuráveis para absorver pequenas variações de contorno/sombra):
    - Sem correspondência em `T1` -> `new_construction`
    - Sem correspondência em `T2` -> `demolition`
    - Correspondência com aumento relevante de área -> `expansion`
    - Correspondência com redução relevante de área -> `reduction`
- [ ] Criar endpoints:
  - [ ] `POST /api/projects/{project_id}/change-analyses`
  - [ ] `GET /api/projects/{project_id}/change-analyses`
  - [ ] `GET /api/change-analyses/{analysis_id}` e `GET /api/change-analyses/{analysis_id}/events` (GeoJSON + filtros por tipo de mudança)
  - [ ] `PATCH /api/change-events/{event_id}` (validação/anotação do analista)
  - [ ] `GET /api/change-analyses/{analysis_id}/export` (GeoJSON / CSV / PDF).

### Tarefas — Frontend
- [ ] Criar aba/seção na sidebar: **Detecção de Mudanças**.
- [ ] Fluxo de seleção de par temporal (`Imagem Anterior T1` e `Imagem Posterior T2`).
- [ ] Visualização comparativa no mapa Leaflet com **controle de cortina (*side-by-side / swipe*)** entre o raster `T1` e o raster `T2`.
- [ ] Destaque colorido por tipo de evento (ex.: verde = nova construção, azul = ampliação, vermelho = demolição) + tabela clicável que centraliza o mapa na ocorrência selecionada.

### Critérios de Conclusão (DoD)
- A comparação entre duas imagens da mesma região gera apenas eventos dentro da área de sobreposição comum, calcula corretamente o saldo de área (`area_delta_m2`) e permite inspeção visual antes/depois na tela.

---

## Etapa D7 — Segurança, Governança e Prontidão para Produção (`v1.0.0`)
**Status:** ⬜ Pendente
**Objetivo:** Endereçar todos os requisitos operacionais e de segurança listados nas observações técnicas do [README.md](./README.md).

### Tarefas
- [ ] **Autenticação e Autorização:**
  - [ ] Modelo de usuários e papéis (`admin`, `analyst`, `viewer`) + autenticação JWT (access/refresh token) ou integração OIDC/OAuth2.
  - [ ] Proteger todos os endpoints de API (exceto `/api/health` e login) e adicionar tela de login no frontend.
- [ ] **Infraestrutura e Rede (Produção):**
  - [ ] Criar `docker-compose.prod.yml` com proxy reverso (**Nginx** ou **Caddy**) terminando **HTTPS/TLS**, servindo o build estático do frontend (`vite build`) e fazendo proxy da API.
  - [ ] Garantir que PostgreSQL e Redis não exponham portas externamente em produção.
  - [ ] Configurar `CORS_ORIGINS` restrito, headers de segurança HTTP e *rate limiting* (especialmente em login e uploads).
- [ ] **Armazenamento, Retenção e Backup:**
  - [ ] Abstrair camada de storage (`StorageBackend`) suportando disco local (`./storage`) e **S3 / MinIO** para ambientes multi-instância.
  - [ ] Criar scripts e documentação de **backup e restore** do PostgreSQL/PostGIS + storage, além de política de retenção/limpeza de derivados temporários.
- [ ] **Observabilidade:**
  - [ ] Logs estruturados em JSON (com `request_id` / `job_id`).
  - [ ] Endpoint de saúde detalhado (API, PostgreSQL/PostGIS, Redis, Worker) e métricas Prometheus opcionais.

### Critérios de Conclusão (DoD)
- Aplicação sobe em modo produção com HTTPS, autenticação obrigatória, build otimizado do frontend, backup testado e nenhuma credencial padrão hardcoded.

---

# PARTE 2 — ETAPAS DE TESTES E VALIDAÇÃO

> **Regra de execução:** Embora os testes estejam organizados em uma trilha dedicada para cobertura completa antes da release, cada etapa de desenvolvimento (`D1`–`D7`) deve incorporar seus respectivos testes unitários e de integração assim que a funcionalidade for implementada, utilizando as etapas `T1`–`T6` abaixo como checklist rigoroso de validação e certificação.

## Etapa T1 — Testes Unitários (Backend e Frontend)
**Status:** ⬜ Pendente
**Objetivo:** Garantir confiabilidade da lógica de negócio, validações geoespaciais e utilitários de interface com execução rápida e sem dependências externas.

### Tarefas
- [ ] **Backend (`pytest` + `pytest-cov`):**
  - [ ] Criar estrutura `backend/tests/unit/` e `backend/pytest.ini`.
  - [ ] Testar `raster_service.py` com GeoTIFFs sintéticos gerados em memória/tmp via `rasterio`:
    - GeoTIFF válido projetado (`EPSG:31983` / `EPSG:32723` -> unidade `"metros"`).
    - GeoTIFF válido geográfico (`EPSG:4326` -> unidade `"graus"`, sem conversão indevida para metros).
    - TIFF sem CRS (deve lançar `RasterValidationError`).
    - Arquivo não-TIFF / corrompido / vazio (deve lançar `RasterValidationError`).
  - [ ] Testar pós-processamento geométrico (fusão de polígonos entre tiles, filtro de área mínima, validação topológica).
  - [ ] Testar regras de classificação de mudanças (nova construção, ampliação, demolição, redução, sem alteração) com polígonos `shapely` controlados.
  - [ ] Testar schemas Pydantic e cálculos auxiliares.
- [ ] **Frontend (`Vitest` + `@testing-library/react`):**
  - [ ] Configurar `vitest` em `frontend/package.json`.
  - [ ] Testar utilitários de formatação (`formatBytes`, áreas m²/ha, datas), cliente `api.ts` (tratamento de erros HTTP) e renderização dos componentes principais (estados vazio, erro, carregando, dados).

### Critérios de Conclusão (DoD)
- Cobertura de testes unitários >= 80% nos serviços críticos (`raster_service`, `tile_service`, `detection`, `area`, `change_detection`).

---

## Etapa T2 — Testes de Integração (API + PostGIS + Storage + Workers)
**Status:** ⬜ Pendente
**Objetivo:** Validar a integração real entre FastAPI, migrações Alembic, PostgreSQL/PostGIS, sistema de arquivos e workers assíncronos.

### Tarefas
- [ ] Configurar ambiente de teste de integração (`backend/tests/integration/`) conectado a um banco PostGIS de teste isolado (com `alembic upgrade head`).
- [ ] Testar fluxo completo de endpoints:
  - [ ] `GET /api/health`
  - [ ] CRUD de `projects` (incluindo cascata de exclusão e limpeza de arquivos no disco).
  - [ ] Upload de GeoTIFF (`201`), rejeição por extensão (`415`), arquivo vazio (`400`), limite de tamanho (`413`), sem CRS (`422`) — verificando que nenhum arquivo temporário sobra em `./storage` após falha.
  - [ ] Download do arquivo original (`200`) e verificação de integridade (hash SHA-256).
  - [ ] Endpoints de preview, tiles XYZ (`200` dentro do footprint, vazio/transparente fora) e `tilejson.json`.
  - [ ] Disparo e conclusão de jobs assíncronos no worker (COG, detecção, comparação).
  - [ ] Consultas espaciais no PostGIS (`ST_Intersects`, `ST_Area`, filtro por `bbox` e por `AOI`) e geração de arquivos de exportação (GeoJSON, CSV, GeoPackage, PDF).

### Critérios de Conclusão (DoD)
- 100% dos endpoints documentados no Swagger cobertos por testes de integração automatizados passando em ambiente limpo.

---

## Etapa T3 — Testes de Precisão Geoespacial e Qualidade da IA
**Status:** ⬜ Pendente
**Objetivo:** Certificar que medições de área, projeções e detecções de telhados/mudanças possuem acurácia técnica confiável para uso territorial real.

### Tarefas
- [ ] **Validação Geodésica/Métrica:**
  - [ ] Criar casos de teste com polígonos sintéticos de dimensões conhecidas (ex.: quadrado exato de `10 m × 10 m = 100 m²` em `EPSG:31983` e em `EPSG:4326`) e validar que o cálculo no PostGIS tem erro relativo `< 1%`.
  - [ ] Validar consistência de alinhamento entre o raster original, os tiles XYZ em `EPSG:3857` e os polígonos sobrepostos no Leaflet (sem deslocamento/shift visual).
- [ ] **Dataset de Benchmark e Validação da IA:**
  - [ ] Montar conjunto pequeno de validação (*ground truth* anotado no QGIS) a partir de ortomosaicos de alta resolução (ex.: recortes do Centro Histórico de Alcântara ~`3 cm/px` + áreas urbanas diversas).
  - [ ] Testar comportamento com imagem de baixa resolução (`samples/santa_luzia_do_tide_ma.tif`, `10 m/px`) verificando que o sistema alerta/bloqueia corretamente antes da inferência de telhados.
  - [ ] Medir e registrar métricas baseline do modelo de telhados: **Precision**, **Recall**, **F1-Score**, **IoU médio** e erro percentual na soma total de área construída.
  - [ ] Validar detecção de mudanças (`T1` vs `T2`) com cenários sintéticos e reais (construção adicionada, ampliação, demolição e deslocamento leve de sombra/georreferenciamento).

### Critérios de Conclusão (DoD)
- Relatório de acurácia registrado, erro de cálculo de área `< 1%` em geometrias conhecidas e limiares mínimos de qualidade da IA definidos e atingidos.

---

## Etapa T4 — Testes End-to-End (E2E) na Interface Web
**Status:** ⬜ Pendente
**Objetivo:** Validar toda a jornada do usuário no navegador real, de ponta a ponta.

### Tarefas
- [ ] Configurar **Playwright** para executar contra a stack completa (Frontend + API + PostGIS + Worker).
- [ ] Automatizar os fluxos críticos:
  - [ ] Login (após Etapa D7) e verificação do indicador de saúde da API.
  - [ ] Criar projeto territorial -> selecionar projeto -> fazer upload de GeoTIFF -> validar metadados exibidos e renderização no mapa.
  - [ ] Alternar camadas no mapa (opacidade do GeoTIFF, footprint, mapa base).
  - [ ] Disparar detecção de telhados -> acompanhar job até concluir -> inspecionar/aprovar/editar um polígono no mapa.
  - [ ] Consultar dashboard de área construída -> desenhar/filtrar por AOI -> baixar exportação (GeoJSON/CSV).
  - [ ] Executar comparação temporal (`T1` vs `T2`) -> inspecionar ocorrências no modo *swipe*.
- [ ] Verificar responsividade (desktop e telas menores) e acessibilidade básica (navegação por teclado, rótulos ARIA, mensagens de erro claras).

### Critérios de Conclusão (DoD)
- Suíte E2E executa sem *flakiness* cobrindo todas as jornadas principais da aplicação.

---

## Etapa T5 — Testes de Performance, Carga e Resiliência
**Status:** ⬜ Pendente
**Objetivo:** Garantir estabilidade operacional com ortomosaicos reais de grande porte e múltiplos acessos simultâneos.

### Tarefas
- [ ] Testar upload, geração de COG e inferência com arquivos reais de grande porte:
  - [ ] Ortomosaico médio (~`150 MB`, ex.: `38.094 × 28.614 px`, `3 cm/px`).
  - [ ] Ortomosaico grande (`500 MB` a `2 GB+`, testando limites configuráveis de `MAX_UPLOAD_MB` e `BigInteger`).
- [ ] Monitorar consumo de **memória RAM, CPU e disco** dos containers (`georoof-api`, `worker`, `georoof-db`) durante tiling e inferência para assegurar ausência de *Out-of-Memory (OOM)* e vazamento de memória.
- [ ] Benchmark do servidor de tiles XYZ (ex.: `k6` ou `locust`) simulando pan/zoom contínuo: alvo **P95 < 300 ms** para tiles em cache/overviews.
- [ ] Testar resiliência: queda/reinício do container `worker` no meio de um job, queda momentânea do PostgreSQL e cancelamento de upload em andamento.

### Critérios de Conclusão (DoD)
- Ortomosaicos de dezenas de milhares de pixels são processados sem OOM, o servidor de tiles responde de forma fluida e o sistema se recupera limpa e previsivelmente de falhas.

---

## Etapa T6 — Testes de Segurança e Pipeline CI/CD
**Status:** ⬜ Pendente
**Objetivo:** Validar a postura de segurança antes de qualquer exposição pública e automatizar a execução contínua de qualidade.

### Tarefas
- [ ] **Checklist de Testes de Segurança:**
  - [ ] Controle de acesso (RBAC): confirmar que `viewer` não pode deletar/editar, requisições sem token retornam `401` e acessos cruzados entre projetos/organizações não autorizadas retornam `403`.
  - [ ] Validação de uploads maliciosos: tentativa de *path traversal* no `filename` (`../../etc/passwd`), arquivos disfarçados com extensão `.tif`, *decompression bombs* / TIFFs malformados.
  - [ ] Revisão de CORS, headers de segurança (HSTS, CSP, X-Content-Type-Options), ausência de segredos hardcoded e portas internas isoladas.
  - [ ] Varredura automática de vulnerabilidades nas dependências (`pip-audit` / `npm audit` / Trivy nas imagens Docker).
- [ ] **Pipeline CI/CD (`.github/workflows/ci.yml`):**
  - [ ] Backend: lint (`ruff`), testes unitários e de integração (`pytest` com serviço PostGIS).
  - [ ] Frontend: verificação de tipos (`tsc -b`), build (`vite build`) e testes unitários (`vitest`).
  - [ ] Build das imagens Docker (`docker compose build`) validado em cada PR.

### Critérios de Conclusão (DoD)
- Nenhum achado crítico/alto de segurança em aberto e pipeline CI verde bloqueando merges com falhas.

---

# Registro de Progresso (Changelog)

> **Instrução para agentes:** Ao concluir qualquer etapa ou bloco relevante de tarefas, adicione uma nova linha no **topo** da tabela abaixo.

| Data | Etapa | Resumo do Avanço | Arquivos Principais | Validação |
| :--- | :--- | :--- | :--- | :--- |
| 2026-12-02 | **Etapa D4 (`v0.4.4` — Precisão IA 2 Canais + Numba CPU)** | Migração da segmentação semântica para **2 canais (R=interior erodido 3×3 com preservação `< 16 px`, G=borda `dilate - eroded`, B=0)** para separar casas coladas/geminadas; **Hard Negative Mining** com polígonos `rejected` e reconstrução/otimização espacial (`STRtree` + recorte por bbox) em `export_postgis_dataset.py` alinhado a `target_gsd=0.20`; atualização do treino (`UnetPlusPlus` `classes=2`, `--img-size 512`, `A.RandomShadow` + `A.RandomGamma`, `FocalDiceLoss` em float32 com pesos `1.0`/`1.5`, métricas no canal 0, `persistent_workers`); atualização do `SemanticOnnxRoofDetector` (`img_size=512`, `clip(probs[0] - 0.85 * probs[1], 0, 1)` com fallback 1 canal) e alinhamento de GSD em `pipeline.py` com `DETECTOR_TARGET_GSD_M`; adição de kernels **Numba** (`@njit(parallel=True, fastmath=True)` com fallback NumPy) em `numba_ops.py` e `download_datasets.py` para pré/pós-processamento ONNX, supressão ExG + fusão Hann em passo único, finalização `float32` in-place (corrigindo promoção `float64`) e geração de bordas por instância em `O(H×W)`. | `training/download_datasets.py`, `training/export_postgis_dataset.py`, `training/train_semantic.py`, `training/requirements.txt`, `backend/app/services/detection/numba_ops.py`, `backend/app/services/detection/semantic_onnx_detector.py`, `backend/app/services/detection/pipeline.py`, `backend/requirements.txt` | `py_compile` ok em todos os 6 módulos; validação real com Numba JIT (`ALL_REAL_NUMBA_TESTS_PASSED`) provando equivalência bit-a-bit das máscaras de instância e kernels de inferência (ExG+Hann `512×512`: `13,53 ms` → `0,44 ms`, **30,7× mais rápido**). Build Docker/treino GPU não executados (daemon Docker desligado neste ambiente). |
| 2026-11-29 | **Ajuste do inicializador Windows** | O controle aguarda a resposta HTTP do frontend e da API antes de considerar a inicialização concluída; em caso de falha/timeout, mostra status e logs recentes, e as opções reiniciar/build reportam erros corretamente. | `GeoRoof-Controle.bat`, `README.md` | `docker compose config --quiet` e `GeoRoof-Controle.bat start` validados; frontend e API responderam HTTP 200. |
| 2026-11-27 | **Etapa D5 (`v0.5.0`)** | Cálculo métrico/geodésico preciso no PostGIS (`compute_metric_area_and_perimeter` usando SRID UTM da imagem dentro da área de uso ou `ST_Area(geometry::geography)` com recálculo automático em criações e edições manuais); tabela PostGIS `aois` (`MULTIPOLYGON SRID 4326` + índice `GIST`, migração Alembic `0004_create_aois_table`); endpoints de AOIs (`GET/POST /api/projects/{project_id}/aois` suportando desenho GeoJSON e upload `.geojson`/`.gpkg` com reprojeção GDAL, `POST .../aois/import`, `DELETE /api/aois/{aoi_id}`); métricas e consolidação espacial (`GET /api/detections/{run_id}/summary`, `GET /api/projects/{project_id}/analytics` e filtro `aoi_id` em `/roofs` usando `ST_Intersects`/`ST_Intersection` e taxa de ocupação via `ST_Union`); exportação SIG/planilha/relatório (`GeoJSON`, `CSV` com UTF-8 BOM para Excel, `GeoPackage` com camadas `telhados`+`aoi`, `Shapefile .zip` via `ogr2ogr` e relatório executivo `PDF` em `reportlab`); nova aba **Análises e Área Construída** na sidebar (`AnalyticsDashboard.tsx`) com KPIs, gráfico de distribuição por faixa de área, gestão/importação/desenho de AOIs persistidas integradas ao `MapView`/`AoiDrawLayer` e botões diretos de exportação. | `backend/alembic/versions/0004_create_aois_table.py`, `backend/app/models/models.py`, `backend/app/schemas/schemas.py`, `backend/app/services/analytics_service.py`, `backend/app/services/export_service.py`, `backend/app/api/routes.py`, `backend/requirements.txt`, `frontend/src/components/AnalyticsDashboard.tsx`, `frontend/src/components/Sidebar.tsx`, `frontend/src/components/AoiDrawLayer.tsx`, `frontend/src/components/MapView.tsx`, `frontend/src/services/api.ts`, `frontend/src/App.tsx`, `frontend/src/styles.css` | Validado em stack Docker (`ALL_D5_TESTS_PASSED`): erro de `0,0000%` em AOIs de referência `100×100 m` (GeoJSON) e `120×80 m` (GeoPackage UTM reprojetado); recálculo imediato ao criar (`200 m²`), editar (`400 m²`) e rejeitar polígonos; integridade dos 5 arquivos exportados validada via `ogrinfo`/ZIP/CSV-BOM/`%PDF-` (incluindo relatório PDF real de Alcântara com `318` telhados e `120.643,03 m²`); `alembic upgrade head → downgrade base → upgrade head` em banco limpo e `tsc -b && vite build` em `4,90s` sem erros. |
| 2026-11-27 | **Etapa D4 (`v0.4.3` — Modelo Semântico Brasileiro ONNX)** | Criação do pipeline isolado de treinamento GPU em `training/` (`PyTorch 2.7.1 + CUDA 12.8` nativo para Blackwell RTX 5060 `sm_120`) focado **100% no Brasil** usando o **`osmarluiz/BSB-Aerial-Dataset`** (3.400 tiles aéreos `512×512` de Brasília, classes `10–14` de edificações/casas) + script de exportação do PostGIS (`export_postgis_dataset.py`); treinamento de **`U-Net++ ResNet34`** em `512×512` (`bfloat16`, perda `BCE+Dice`, *augmentations* de cor/iluminação) e exportação automática para **`storage/models/georoof-semantic-v1.onnx`** (`99,5 MB`); integração do motor **`SemanticOnnxRoofDetector`** (`onnxruntime` CPU otimizado para o Xeon E-2436) com **fusão suave por janela 2D de Hann** (zero cortes de borda de tile) e supressão de vegetação ExG por pixel. | `training/Dockerfile`, `training/requirements.txt`, `training/download_datasets.py`, `training/export_postgis_dataset.py`, `training/train_semantic.py`, `training/README.md`, `backend/requirements.txt`, `backend/app/services/detection/semantic_onnx_detector.py`, `backend/app/services/detection/factory.py`, `backend/app/services/detection/pipeline.py`, `backend/app/core/config.py`, `backend/app/api/routes.py`, `docker-compose.yml` | Treino na **RTX 5060 8 GB** atingiu **`Val IoU = 85,33%` / `F1 = 92,08%`** (Época 13) e **`Test IoU = 84,07%` / `F1 = 91,34%`** (`P = 91,44%`, `R = 91,25%`) em 200 tiles brasileiros inéditos; validado no ortomosaico completo de Alcântara (`38.094×28.614 px`) em **54,9s em CPU** via ONNX Runtime gerando **318 polígonos/blocos edificados** (`100% ST_IsValid`, **120.643,0 m²** de cobertura de telhados, zero cortes de borda). |
| 2026-11-27 | **Etapa D4 (`v0.4.2` — Recorte AOI & Correção de Bordas)** | Adição das ferramentas de recorte de área de análise (**AOI** por retângulo ou polígono livre via Leaflet-Geoman) diretamente no mapa e integração automática ao modal de detecção (`aoi_geojson`, com cálculo instantâneo de área e alternância entre área recortada ou imagem inteira); correção dos cortes verticais/horizontais nas bordas entre tiles aumentando `DETECTOR_TILE_OVERLAP` para `256 px`, descartando fragmentos decapitados na faixa de sobreposição interna (`seam_fragments_dropped`) e priorizando polígonos intactos sobre recortados no NMS espacial (`STRtree`). | `backend/app/core/config.py`, `backend/app/services/detection/pipeline.py`, `docker-compose.yml`, `.env.example`, `frontend/src/components/AoiDrawLayer.tsx`, `frontend/src/components/MapView.tsx`, `frontend/src/components/RoofDetectionModal.tsx`, `frontend/src/components/ProcessingQueuePanel.tsx`, `frontend/src/App.tsx` | Validado em Alcântara (`38.094×28.614 px`, 3 cm/px): teste com recorte AOI (`aoi_applied=true`) concluiu em 40,8s (`116` telhados, `14.769 m²`, `66` fragmentos cortados de borda descartados); `tsc -b && vite build` passou em 6,75s sem erros. |
| 2026-11-27 | **Etapa D4 (`v0.4.1` — Precisão & Perfis)** | Adição de 3 perfis de análise (**Rápido** `yolov8s` `0,22 m/px`, **Balanceado** `yolov8m` `0,16 m/px` e **Alta Precisão** `yolov8m` multi-escala `0,12+0,22 m/px` + refinamento de bordas **MobileSAM** em lote por tile); filtro espectral anti-vegetação RGB (**ExG**); regularização geométrica ortogonal (**90°**) com guarda de fidelidade IoU; suporte a modelos customizados `.pt`/`.onnx` (`DETECTOR_CUSTOM_MODEL_PATH`) e tuning de threads CPU (`DETECTOR_CPU_THREADS`) para servidores Xeon; barra **Velocidade ↔ Precisão** no modal de detecção com toggles e badges de perfil na fila e no seletor de execuções. | `backend/app/services/detection/profiles.py`, `backend/app/services/detection/yolo_detector.py`, `backend/app/services/detection/factory.py`, `backend/app/services/detection/pipeline.py`, `backend/app/api/routes.py`, `backend/app/workers/tasks.py`, `frontend/src/components/RoofDetectionModal.tsx`, `frontend/src/components/ProcessingQueuePanel.tsx`, `frontend/src/components/MapView.tsx` | Benchmark em Alcântara (`38.094×28.614 px`, 3 cm/px): perfil **Balanceado** concluiu a imagem completa em 82,4s (`301` telhados, `100% ST_IsValid`, `50.605,8 m²`); perfil **Alta Precisão** (AOI central) executou multi-escala + MobileSAM (`249` bordas refinadas, `144` telhados, `100% ST_IsValid`); `tsc -b && vite build` passou em 5,86s sem erros. |
| 2026-11-27 | **Etapa D4 (`v0.4.0`)** | Camada desacoplada de IA (`backend/app/services/detection/` com interface `RoofDetector`, motor **YOLOv8-Seg** `yolov8s-building-seg` configurável CPU/CUDA com cache em `/app/storage/models/`), pré-validação de resolução espacial (bloqueio `> 1,0 m/px`, recomendação `<= 0,30 m/px`), pipeline em janela deslizante `1024×1024` com *overlap* `128 px`, escalonamento inteligente de GSD via *overviews* COG + *skip* de bordas vazias, vetorização (`rasterio.features.shapes` + `shapely`), NMS espacial por IoU (`STRtree`) e validação topológica; tabelas PostGIS `detection_runs` e `roof_polygons` (`GIST` + migração Alembic `0003`); task Celery `georoof.roof_detection`; 6 endpoints REST (`detect-roofs`, `detections`, `roofs` GeoJSON + CRUD/edição com recálculo geodésico `ST_Area(geography)`); interface frontend com modal de detecção, camada vetorial estilizada por confiança/status, popup + painel inspetor (**Aprovar/Rejeitar/Editar/Excluir**) e desenho/edição de vértices com **Leaflet-Geoman**. | `backend/alembic/versions/0003_create_detection_tables.py`, `backend/app/services/detection/*`, `backend/app/workers/tasks.py`, `backend/app/api/routes.py`, `frontend/src/components/RoofDetectionModal.tsx`, `frontend/src/components/RoofInspectorPanel.tsx`, `frontend/src/components/RoofEditorLayer.tsx`, `frontend/src/components/MapView.tsx`, `frontend/src/App.tsx` | Validado E2E no ortomosaico real de Alcântara (`38.094×28.614 px`, 3 cm/px): **417 telhados** detectados em 58,4s em CPU (`100% ST_IsValid`, `56.664,3 m²`, índice GIST ativo); Sentinel-2 (`10 m/px`) bloqueado com HTTP `422`; CRUD manual/edição recalculou área geodésica (`100,0 m²` → `200,01 m²`, status `edited`); `alembic upgrade/downgrade/upgrade` em banco limpo e `tsc -b && vite build` sem erros. |
| 2026-11-27 | **Etapa D3 (`v0.3.0`)** | Adição de **Redis** (`redis:7-alpine`) e serviço **Celery `worker`** no `docker-compose.yml`; modelo `ProcessingJob` (`processing_jobs`) com migração Alembic `0002_create_processing_jobs`; migração da geração de COG/overviews/máscara/preview pós-upload para task assíncrona (`georoof.cog_generation`) com retries, timeouts configuráveis e recuperação automática de jobs órfãos (`worker_ready` e startup); novos endpoints `GET /api/jobs`, `GET /api/jobs/{job_id}`, `POST /api/jobs/{job_id}/cancel` e `POST /api/images/{image_id}/prepare-cog`; painel `ProcessingQueuePanel` no frontend com progresso em tempo real, cancelamento e atualização automática de camadas via polling controlado. | `docker-compose.yml`, `.env.example`, `backend/alembic/versions/0002_create_processing_jobs.py`, `backend/app/workers/celery_app.py`, `backend/app/workers/tasks.py`, `backend/app/api/routes.py`, `frontend/src/components/ProcessingQueuePanel.tsx`, `frontend/src/App.tsx` | Validado em stack Docker completo (5 containers): healthcheck DB+Redis ok, upload assíncrono retornou HTTP 201 em 122 ms, worker Celery concluiu COG/preview em segundo plano (`progress=100%`), cancelamento (`200`/`409`), recuperação automática de job órfão e `tsc -b && vite build` sem erros. |
| 2026-11-27 | **Etapa D2 (`v0.2.1` — Refinamento GIS)** | Remoção inteligente de fundo branco/preto externo (*collar removal*) via *trimap* 3 zonas conectado às bordas (`collar_mask.tif`, ~18 KB) com refinamento pixel-a-pixel em zoom alto (preservando telhados brancos internos) e parâmetro `trim_collar`; adição de camada transparente de rótulos de ruas (CARTO Voyager Labels em `<Pane>` acima do GeoTIFF) e toggles **Sem fundo** e **Ruas** no mapa Leaflet. | `backend/app/services/tile_service.py`, `backend/app/api/routes.py`, `frontend/src/services/api.ts`, `frontend/src/components/MapView.tsx` | Validado no ortomosaico de Alcântara (`38.094×28.614`): `collar_mask.tif` de 18,6 KB removeu 57,6% de fundo branco externo mantendo 100% de opacidade nos telhados centrais (`Z15` em 108 ms, `Z22` em 133 ms, canto branco em `204` em 58 ms); `tsc -b && vite build` sem erros. |
| 2026-11-26 | **Etapa D2 (`v0.2.0`)** | Implementação de preparação visual COG com *overviews* (`./storage/derived/{image_id}/visual_cog.tif`) e tratamento de 16-bit/multibanda/nodata, servidor de tiles XYZ em `EPSG:3857` com seleção automática de *overview* (`overview_level`), `ETag`/`Cache-Control`/`304`/`204`, endpoints `preview.png` e `tilejson.json`, e controles completos no mapa Leaflet (sobreposição GeoTIFF, seletor de mapa base OSM/Satélite/Neutro, slider de opacidade, toggles Raster/Footprint, botão Centralizar e miniaturas de preview). | `backend/app/services/tile_service.py`, `backend/app/api/routes.py`, `backend/app/schemas/schemas.py`, `frontend/src/components/MapView.tsx`, `frontend/src/components/ImageMetadataPanel.tsx`, `frontend/src/components/ImageLibraryTable.tsx` | Validado em produção local com Sentinel-2 (`722×664`, tiles 35–45 ms), ortomosaico drone de Alcântara (`38.094×28.614`, 142 MB, Z15 em 178 ms e Z22 em 114 ms, preview em 31 ms), teste sintético 16-bit 4 bandas com nodata transparente e `tsc -b && vite build` sem erros. |
| 2026-11-26 | **Etapa D1 (`v0.1.5`)** | Configuração do Alembic (`0001_initial_schema`) com suporte a GeoAlchemy2, migração de `file_size_bytes` para `BigInteger`, timestamps UTC timezone-aware, extração de `dtype`/`nodata_value`/`is_cog`/`resolution_meters_approx`, suporte a `acquisition_date` no upload/PATCH, CRUD completo (`PATCH`/`DELETE`) com limpeza física de arquivos em `./storage`, padronização do `.gitignore`/`.env.example` e modularização completa do frontend React/TypeScript (`services/api.ts` + `components/`). | `backend/alembic/`, `backend/app/models/models.py`, `backend/app/services/raster_service.py`, `backend/app/api/routes.py`, `frontend/src/services/api.ts`, `frontend/src/components/*`, `frontend/src/App.tsx` | `alembic upgrade head` validado do zero e sobre banco existente; `tsc -b && vite build` sem erros; teste E2E automatizado de CRUD completo e remoção de arquivos órfãos em `/app/storage`. |
| 2026-11-26 | Baseline (`MVP 0.1.0`) + Roadmap | Análise completa do repositório existente (`backend`, `frontend`, `database`, `docker-compose.yml`, `README.md`) e criação do roadmap oficial dividido em etapas de desenvolvimento (`D1`–`D7`) e testes (`T1`–`T6`), com protocolo operacional para agentes. | `ROADMAP.md`, `AGENTS.md` | Revisão manual contra código atual e testes manuais de ingestão com GeoTIFF Sentinel-2 (Santa Luzia do Tide - MA) e drone 3 cm/px (Alcântara - MA). |
