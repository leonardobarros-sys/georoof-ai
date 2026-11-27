# GeoRoof AI — Pipeline de Treinamento GPU (Opção A: Segmentação Semântica — 100% Brasil)

Ambiente Docker isolado com **PyTorch 2.7.1 + CUDA 12.8** (suporte nativo à arquitetura Blackwell `sm_120`, ex.: **RTX 5060 8 GB**) para treinar modelos de segmentação semântica de telhados brasileiros (`U-Net++`) e exportar direto para **ONNX** otimizado para execução em CPU no servidor do campus (**Intel Xeon E-2436**).

## Dataset Base (100% Brasil)
- **`osmarluiz/BSB-Aerial-Dataset`** (Universidade de Brasília — CC-BY-4.0): **3.400 tiles aéreos `512×512` em `0,24 m/px`** (`3.000` treino, `200` validação, `200` teste) com máscaras precisas de `House`, `Res. Building`, `Comm. Building`, `Comm. Building Block` e `Small Construction`.
- **Ajuste fino local (opcional):** polígonos aprovados/editados/manuais do próprio PostGIS do GeoRoof AI (ex.: Alcântara e outros municípios brasileiros).

## 1. Construir imagem de treinamento
```bash
docker build -t georoof-trainer ./training
```

## 2. Baixar e preparar o BSB-Aerial-Dataset (Brasil)
```bash
docker run --rm -v "${PWD}/training/data:/workspace/data" georoof-trainer python download_datasets.py
```

## 3. (Opcional) Exportar telhados revisados do PostGIS para ajuste fino adicional
```bash
docker run --rm --network georoof-ai_default \
  -v "${PWD}/storage:/app/storage:ro" \
  -v "${PWD}/training/data:/workspace/data" \
  georoof-trainer python export_postgis_dataset.py
```

## 4. Treinar na RTX 5060 e exportar `.onnx` direto para `./storage/models/`
```bash
docker run --rm --gpus all --shm-size=4g \
  -v "${PWD}/training/data:/workspace/data" \
  -v "${PWD}/training/runs:/workspace/runs" \
  -v "${PWD}/storage:/storage" \
  georoof-trainer python train_semantic.py --epochs 28 --batch-size 8 --img-size 512
```

O modelo final é salvo automaticamente em `./storage/models/georoof-semantic-v1.onnx` (+ metadados `.json`), pronto para uso imediato no `georoof-worker` em CPU ou GPU.
