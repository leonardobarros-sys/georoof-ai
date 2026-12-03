# GeoRoof AI (`v0.5.1`)

Plataforma geoespacial *full-stack* para ingestão de imagens aéreas/drone (GeoTIFF), visualização cartográfica em alta resolução (COG + tiles XYZ), detecção automática de telhados com Inteligência Artificial, edição vetorial interativa, análise de área construída por Áreas de Interesse (AOIs), ciclo contínuo de *fine-tuning* (*Active Learning*) e exportação para softwares SIG e relatórios executivos.

> **Progresso oficial do projeto:** consulte o [ROADMAP.md](./ROADMAP.md) (Etapas **D1 a D5 concluídas** na branch `develop`).

## Principais Funcionalidades (`v0.5.1`)

### 1. Gestão de Projetos e Ingestão de GeoTIFF (Etapa D1)

* Cadastro, edição e exclusão (`CRUD`) de projetos territoriais (município, UF e descrição).
* Upload de imagens **GeoTIFF** (`.tif` / `.tiff`) com suporte a arquivos grandes (`BigInteger`), registro de data de aquisição (`acquisition_date`) e limpeza automática de arquivos originais/derivados ao excluir.
* Validação rigorosa de raster e CRS via `rasterio`/`GDAL`, extração de metadados completos (`dtype`, `nodata_value`, `is_cog`, resolução métrica aproximada `GSD`, bandas, dimensões e *footprint* em `EPSG:4326`).
* Schema versionado com **Alembic + PostGIS + GeoAlchemy2**.

### 2. Visualização Cartográfica no Mapa — COG e Tiles XYZ (Etapa D2)

* Geração automática de **Cloud Optimized GeoTIFF (`visual_cog.tif`)** com *overviews* piramidais, normalização 16-bit/multibanda e preservação do arquivo original.
* Remoção inteligente de fundo branco/preto nas bordas externas (*collar removal* via *trimap* 3 zonas, preservando telhados claros internos).
* Servidor de tiles XYZ (`256×256`, `EPSG:3857`) com `ETag`/`Cache-Control`, previews PNG 512 px e `TileJSON 3.0`.
* Mapa interativo Leaflet com seletor de mapa base (**OpenStreetMap**, **Satélite**, **Neutro**), controle de opacidade, toggle **Sem fundo**, camada transparente de **rótulos de ruas**, *footprint* e centralização automática.

### 3. Processamento Assíncrono e Fila de Jobs (Etapa D3)

* Orquestração em segundo plano com **Redis + Celery (`georoof-worker`)** para preparo de COG/overviews e inferência de IA.
* Rastreamento persistente em `processing_jobs` com progresso (`0–100%`), cancelamento, retries, timeouts configuráveis e recuperação automática de jobs órfãos.
* Painel **Fila de Processamento** no frontend com atualização controlada por polling.

### 4. Detecção de Telhados com IA, Otimização CPU e Edição Vetorial (Etapa D4)

* **Motor Semântico Brasileiro de 2 Canais em ONNX (padrão em `DETECTOR_ENGINE=auto`):** modelo `U-Net++ (ResNet34)` com saída dupla (`Canal 0 = interior erodido` e `Canal 1 = borda/contato` para separação de casas geminadas), treinado no `BSB-Aerial-Dataset` e refinado via *fine-tuning* com recortes do PostGIS (*Hard Negative Mining* para redução de falsos positivos em sombras).
  * **Métricas atuais (conjunto de teste brasileiro):** `Test IoU = 0.8304` | `F1 = 0.9073` | `Precisão = 0.9221` | `Recall = 0.8930`.
  * **Otimizações de inferência em CPU:** execução via `onnxruntime` com **TTA em lote (`batch=4`)**, pós-processamento e fusão de canais acelerados com **Numba (`@njit` paralelo)**, fusão suave por janela 2D de Hann (zero cortes de borda entre tiles) e supressão de vegetação ExG por pixel.
* **Fallback / Perfis alternativos:** `YOLOv8-Seg` (`yolov8s` / `yolov8m`) + refinamento opcional com `MobileSAM`, filtro anti-vegetação RGB (**ExG**) e regularização ortogonal (**90°**).
* **Pré-validação de GSD:** bloqueia imagens de resolução muito grossa (`> 1,0 m/px`, ex.: Sentinel-2) salvo override explícito.
* **Perfis de análise** (**Rápido**, **Balanceado**, **Alta Precisão**) e ferramenta de **recorte de área (AOI)** por retângulo ou polígono livre para executar a IA apenas em uma quadra/região.
* **Revisão, edição vetorial e *Active Learning* (`Leaflet-Geoman`):** aprovar, rejeitar, excluir, desenhar telhados manualmente e arrastar vértices com recálculo imediato de área e perímetro no PostGIS. Polígonos revisados (`approved`/`edited`) e descartados (`rejected`) podem ser exportados diretamente para novas rodadas de *fine-tuning*.

### 5. Cálculo de Área Construída, AOIs, Dashboard e Exportações (Etapa D5)

* **Precisão métrica no PostGIS:** cálculo de `area_m2` e `perimeter_m` utilizando a projeção métrica (SRID UTM) da imagem quando compatível com a área de uso, com fallback elipsoidal WGS84 (`ST_Area(geometry::geography)`).
* **Áreas de Interesse (`aois`):** tabela PostGIS (`MULTIPOLYGON SRID 4326` com índice `GIST`) para bairros, quadras, lotes ou setores censitários — criação por desenho no mapa ou importação de **GeoJSON** (`.geojson`/`.json`) e **GeoPackage** (`.gpkg`, com reprojeção automática via GDAL).
* **Aba "Análises e Área Construída":** cartões de KPI (total de edificações, área total em m² e hectares, área média/mediana/mínima/máxima, **% taxa de ocupação** na AOI via `ST_Intersection`/`ST_Union`), gráfico de distribuição por faixas de tamanho (`<50`, `50–100`, `100–200`, `200–500`, `>500 m²`), status de curadoria e consolidação por projeto.
* **Exportações prontas para SIG, Excel e gestão:**
  * **GeoJSON** (`.geojson`)
  * **GeoPackage** (`.gpkg` com camadas `telhados` e `aoi`, pronto para QGIS)
  * **Shapefile** (`.zip` com `.shp`, `.shx`, `.dbf`, `.prj`, `.cpg`)
  * **CSV** (UTF-8 BOM compatível com Microsoft Excel)
  * **Relatório Executivo PDF** (`reportlab`) com KPIs, metadados da imagem/modelo, gráfico de distribuição, resumo por AOI e Top 15 maiores edificações.

---

## Por que usamos CUDA, ONNX e Numba?

O pipeline de IA do GeoRoof separa claramente o ambiente pesado de **treinamento** do ambiente leve de **produção**, usando a ferramenta ideal para cada etapa:

* **CUDA (Treinamento e *Fine-Tuning*):** Usado exclusivamente na fase de treino em GPU (como Tesla T4 no Google Colab ou GPUs NVIDIA locais) com precisão mista (`float16`). Permite processar milhares de tiles `512×512` em minutos, reduzindo cada época de mais de 10 minutos para ~3 minutos.
* **ONNX Runtime (Inferência em Produção):** Em vez de exigir uma GPU dedicada ou o peso completo do PyTorch no servidor de produção, o modelo treinado é exportado para o formato aberto `.onnx`. O `onnxruntime` otimiza o grafo da rede neural para rodar com alta eficiência diretamente na **CPU do servidor** (com suporte a inferência em lote `batch=4` no TTA).
* **Numba (`@njit` paralelo):** Após o ONNX gerar os *logits* de 2 canais, o pós-processamento em Python/NumPy puro criaria vários arrays intermediários na RAM. O Numba compila a função de *sigmoid* + subtração de bordas (`_fused_sigmoid_border_batch`) diretamente para código de máquina nativo (velocidade de C), rodando em paralelo nos núcleos da CPU.

### Sobre a Pré-compilação (*Warm-up*) na 1ª Execução

A primeira detecção realizada após subir ou reiniciar o container `georoof-worker` é naturalmente alguns segundos mais lenta (~2 a 5 segundos extras), pois o sistema:
1. Carrega os pesos do modelo `.onnx` na memória RAM.
2. Compila a função do Numba para a arquitetura da CPU e salva o binário em cache (`cache=True`).

**Isso não influencia nem contamina o resultado das análises seguintes.** Apenas o código compilado e os pesos fixos do modelo ficam em memória — nunca os pixels ou dados de imagens anteriores. A partir da 2ª execução, todas as detecções rodam em velocidade máxima e de forma totalmente independente.

---

## Arquitetura (Docker Compose)

A pilha local sobe **5 containers**:

| Serviço | Container | Stack / Papel | Porta |
| :--- | :--- | :--- | :--- |
| `db` | `georoof-db` | PostgreSQL 16 + PostGIS 3.4 | interna (`5432`) |
| `redis` | `georoof-redis` | Redis 7 (broker/backend Celery) | interna (`6379`) |
| `backend` | `georoof-api` | FastAPI + SQLAlchemy + Alembic + GDAL + ReportLab | `8000` |
| `worker` | `georoof-worker` | Celery 5.4 + ONNX Runtime + Numba + PyTorch/Ultralytics + Rasterio | — |
| `frontend` | `georoof-web` | React 18 + TypeScript + Vite 6 + Leaflet + Geoman | `5173` |

---

## Requisitos

* **Docker Desktop** (Windows/macOS) ou **Docker Engine + Docker Compose v2** (Linux) em execução.
* **Git + Git LFS** (já incluso no Git for Windows) para baixar os GeoTIFFs de exemplo em `samples/`.
* Arquivo **GeoTIFF georreferenciado** (`.tif` / `.tiff`) com CRS definido (para detecção de telhados, recomenda-se ortomosaico aéreo/drone com `GSD <= 0,30 m/px`).
* *(Opcional — treinamento / fine-tuning)* GPU NVIDIA local (com NVIDIA Container Toolkit) ou **Google Colab (GPU Tesla T4)** para executar o pipeline em [`training/`](./training/README.md).

---

## Como Executar

### Modo rápido (sem precisar abrir terminal)

* **Windows:** dê um clique duplo em [`GeoRoof-Controle.bat`](./GeoRoof-Controle.bat) (você também pode criar um atalho dele na Área de Trabalho). O menu permite iniciar, parar, reiniciar, reconstruir após `git pull`, ver status/logs e abrir o navegador automaticamente.
* Ao iniciar ou reconstruir, o controle aguarda o frontend e a API responderem (até 180 segundos) antes de abrir o navegador; se houver falha, exibe o status e os logs recentes dos containers.
* **Linux / macOS:** na primeira vez, dê permissão de execução com `chmod +x georoof.sh` e depois execute `./georoof.sh` (ou `./georoof.sh start`, `./georoof.sh stop`, `./georoof.sh build`).

### Via terminal (Docker Compose)

1. Copie `.env.example` para `.env` e ajuste senhas ou variáveis desejadas:
   ```bash
   cp .env.example .env
   ```
2. Suba todos os serviços com build:
   ```bash
   docker compose up -d --build
   ```
3. Acesse os endereços:
   * **Frontend:** http://localhost:5173
   * **API:** http://localhost:8000
   * **Documentação Swagger (OpenAPI):** http://localhost:8000/docs
   * **Health check (PostgreSQL + Redis):** http://localhost:8000/api/health

> **Imagens GeoTIFF de exemplo (`samples/`):** o repositório inclui 3 GeoTIFFs prontos para teste (Alcântara, Canadá e Santa Luzia do Tide) em [`samples/`](./samples/README.md) via **Git LFS**. Após clonar, rode `git lfs install && git lfs pull` caso os arquivos ainda estejam como ponteiros LFS.

> **Nota sobre modelos de IA (ONNX):** para ativar o motor semântico brasileiro em `./storage/models/`, coloque **todos os arquivos exportados juntos** na mesma pasta:
>
> * `georoof-semantic-v1.onnx` (grafo do modelo)
> * `georoof-semantic-v1.onnx.data` (pesos externos gerados pelo exportador PyTorch/ONNX)
> * `georoof-semantic-v1.json` (metadados, normalização e métricas)
>
> Com `DETECTOR_ENGINE=auto`, o worker carrega o modelo automaticamente após `docker compose restart worker`. Caso não exista, o sistema faz fallback automático para o `YOLOv8-Seg`.

Para encerrar os containers:
```bash
docker compose down
```

Para apagar também os dados do banco (**ATENÇÃO: ação destrutiva**):
```bash
docker compose down -v
```

---

## Fluxo de Uso e Melhoria Contínua (*Active Learning*)

1. **Criar projeto e importar GeoTIFF:** na aba **Imagens e projetos**, crie um projeto, selecione a data de aquisição (opcional) e envie um arquivo `.tif`/`.tiff`. O worker preparará automaticamente o COG e as pirâmides XYZ em segundo plano.
2. **Explorar o mapa:** ajuste opacidade, mapa base, rótulos de ruas e remoção de fundo branco/preto (*Sem fundo*).
3. **Detectar telhados:** clique em **Detectar telhados** (na imagem inteira ou após recortar uma região com **Recortar área / Polígono AOI**), escolha o perfil (**Rápido**, **Balanceado** ou **Alta Precisão**) e acompanhe o progresso na fila.
4. **Revisar e editar vetores:** clique sobre qualquer telhado no mapa para aprovar, rejeitar, excluir ou arrastar vértices; use **Desenhar telhado** para cadastrar construções manualmente.
5. **Analisar áreas e exportar:** abra a aba **Análises e Área Construída**, salve AOIs desenhadas no mapa ou importe arquivos `.geojson`/`.gpkg`, filtre os KPIs e a **Taxa de Ocupação (%)** por AOI e baixe os resultados em **GeoJSON**, **GeoPackage**, **Shapefile**, **CSV** ou **PDF**.
6. *(Opcional)* **Refinar a IA com suas correções:** exporte os polígonos aprovados, editados e rejeitados do PostGIS via `training/export_postgis_dataset.py` e execute uma rodada curta de *fine-tuning* (`train_semantic.py --resume ...`) no Google Colab ou GPU local para adaptar o modelo ao padrão de telhados e iluminação da sua região.

---

## Principais Endpoints da API (`v0.5.1`)

### Saúde e Projetos

* `GET /api/health` — status de API, PostgreSQL e Redis
* `GET /api/projects`, `POST /api/projects`
* `GET /api/projects/{project_id}`, `PATCH /api/projects/{project_id}`, `DELETE /api/projects/{project_id}`

### Imagens, COG e Tiles XYZ

* `GET /api/images?project_id=...`
* `POST /api/images/upload` (`multipart`: `file`, `project_id`, `acquisition_date`)
* `GET /api/images/{image_id}`, `PATCH /api/images/{image_id}`, `DELETE /api/images/{image_id}`
* `GET /api/images/{image_id}/download`
* `POST /api/images/{image_id}/prepare-cog`
* `GET /api/images/{image_id}/preview.png?trim_collar=true`
* `GET /api/images/{image_id}/tilejson.json`
* `GET /api/images/{image_id}/tiles/{z}/{x}/{y}.png?trim_collar=true`

### Fila de Jobs Assíncronos

* `GET /api/jobs`, `GET /api/jobs/{job_id}`, `POST /api/jobs/{job_id}/cancel`

### Detecção de Telhados e Edição Vetorial

* `POST /api/images/{image_id}/detect-roofs`
* `GET /api/images/{image_id}/detections`
* `GET /api/detections/{run_id}/roofs` (filtros: `bbox`, `aoi_id`, `min_confidence`, `review_status`, `include_rejected`)
* `POST /api/detections/{run_id}/roofs` (cadastro manual)
* `PATCH /api/roofs/{roof_id}` (status de revisão e/ou geometria com recálculo métrico PostGIS)
* `DELETE /api/roofs/{roof_id}`

### Áreas de Interesse (AOIs), Análises e Exportações

* `GET /api/projects/{project_id}/aois`
* `POST /api/projects/{project_id}/aois` (JSON GeoJSON ou `multipart/form-data` com `.geojson`/`.json`/`.gpkg`)
* `POST /api/projects/{project_id}/aois/import` (upload tipado OpenAPI)
* `DELETE /api/aois/{aoi_id}`
* `GET /api/detections/{run_id}/summary` (`aoi_id`, `include_rejected`, `min_confidence`)
* `GET /api/projects/{project_id}/analytics` (`include_rejected`)
* `GET /api/detections/{run_id}/export?format=geojson|csv|gpkg|shp` (`aoi_id`, `include_rejected`, `min_confidence`)
* `GET /api/detections/{run_id}/report.pdf` (`aoi_id`, `include_rejected`, `min_confidence`)

---

## Estrutura do Repositório

```text
georoof-ai/
├── backend/
│   ├── alembic/                 # Migrações versionadas (0001 a 0004)
│   └── app/
│       ├── api/                 # Rotas FastAPI (routes.py)
│       ├── core/                # Configurações (pydantic-settings)
│       ├── db/                  # Sessão SQLAlchemy
│       ├── models/              # Modelos ORM + PostGIS (Project, ImageAsset, ProcessingJob, DetectionRun, RoofPolygon, AreaOfInterest)
│       ├── schemas/             # Contratos Pydantic v2
│       ├── services/
│       │   ├── detection/       # Motores de IA (Semantic ONNX 2-canais + Numba, YOLO/MobileSAM, perfis, pipeline)
│       │   ├── raster_service.py
│       │   ├── tile_service.py
│       │   ├── analytics_service.py
│       │   └── export_service.py
│       └── workers/             # Celery app e tasks assíncronas
├── frontend/
│   └── src/
│       ├── components/          # MapView, AoiDrawLayer, RoofEditorLayer, AnalyticsDashboard, Sidebar, etc.
│       ├── services/            # Cliente HTTP tipado (api.ts)
│       ├── types.ts
│       └── App.tsx
├── training/                    # Pipeline de treinamento e fine-tuning (Colab/CUDA -> ONNX + export PostGIS)
├── database/                    # init.sql (extensões postgis e pgcrypto)
├── storage/                     # GeoTIFFs originais, derivados COG e modelos ONNX (gitignored)
├── docker-compose.yml
├── .env.example
└── ROADMAP.md
```

---

## Próximas Etapas (Roadmap)

* **Etapa D6 (`v0.6.0`):** Detecção de mudanças temporais (`T1` vs `T2`) — novas construções, ampliações e demolições na zona de sobreposição comum.
* **Etapa D7 (`v1.0.0`):** Autenticação JWT, RBAC, storage S3/MinIO, observabilidade e hardening para produção.
* **Trilha de Testes (`T1`–`T6`):** Suíte automatizada (pytest, Vitest, Playwright E2E, qualidade geoespacial, carga e segurança/CI).

---

## Observações Técnicas e Segurança

* O upload aceita exclusivamente **GeoTIFF georreferenciado** com CRS válido (JPEG/PNG/TIFF sem georreferenciamento são rejeitados).
* Todas as geometrias vetoriais (`footprint`, `roof_polygons`, `aois`) são padronizadas em `EPSG:4326` no PostGIS com índices espaciais `GIST`, enquanto áreas e perímetros são calculados em projeção métrica UTM ou via `geography` WGS84 (nunca em graus).
* **Produção:** antes de expor a aplicação publicamente, habilite HTTPS, autenticação/autorização (Etapa D7), rotação de segredos do `.env`, política de backups e mantenha PostgreSQL e Redis inacessíveis externamente.
