# GeoRoof AI — Documentação do Treinamento, Otimizações e Guia de Melhorias

Este documento consolida todo o processo realizado para treinar, exportar, otimizar e refinar a inteligência artificial de detecção de telhados do **GeoRoof AI**, além de apresentar um guia prático detalhado de **onde e como aplicar** os próximos ajustes, testes e retreinos.

---

## 1. Resumo do Que Foi Feito

### 1.1. Arquitetura e Estratégia do Modelo

* **Arquitetura:** `U-Net++` com encoder `resnet34` (via `segmentation-models-pytorch`).
* **Saída de 2 Canais (Separação de Casas Coladas):**
  * **Canal 0:** Interior erodido do telhado.
  * **Canal 1:** Borda / zona de contato entre telhados adjacentes.
* **Ambiente de Treinamento:** Migrado para o **Google Colab (GPU Tesla T4)** devido à limitação de GPU local (RX 580).
* **Otimização de Treino na T4:** Substituição de `torch.bfloat16` por `torch.float16` com `torch.amp.GradScaler("cuda")`, reduzindo o tempo por época de **>10–23 minutos** para **~3,1 a 4,4 minutos**.

### 1.2. Evolução dos Treinos e Métricas

| Rodada | Dataset Utilizado | Épocas | Learning Rate | Best Val IoU | Test IoU (BR) | Test F1 | Precisão (P) | Recall (R) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **v1 (Base)** | `BSB-Aerial-Dataset` (3.000 treino / 200 val / 200 teste) | 22 | Padrão | `0.8391` | `0.8200` | `0.9011` | `0.9082` | `0.8942` |
| **v2 (Fine-Tuning)** | `BSB-Aerial-Dataset` + 153 recortes do PostGIS (91 positivos + 62 *hard negatives*, `custom-repeat=8`) | 8 (via `--resume`) | `1e-4` | `0.8341` | **`0.8304`** | **`0.9073`** | **`0.9221`** | `0.8930` |

### 1.3. Exportação ONNX e Integração no Servidor (`servezin`)

* **Formato ONNX:** Exportado com dimensões dinâmicas (`batch`, `height`, `width`), gerando **3 arquivos obrigatórios** que devem permanecer juntos em `./storage/models/`:
  * `georoof-semantic-v1.onnx` (grafo do modelo)
  * `georoof-semantic-v1.onnx.data` (pesos externos ~99,4 MB)
  * `georoof-semantic-v1.json` (metadados e normalização)

### 1.4. Otimizações Aplicadas no Backend (`SemanticOnnxRoofDetector`)

* **Dependência adicionada em `backend/requirements.txt`:** `numba>=0.60.0`
* **Batching no TTA (`batch=4`):** As 4 orientações (original, flip H, flip V, rot90) são empilhadas e enviadas juntas em uma única chamada ao `session.run`.
* **Pós-processamento com Numba (`@njit`):** Função `_fused_sigmoid_border_batch` compilada com `parallel=True, fastmath=True, cache=True` para calcular sigmoid e subtração da borda em uma única passada paralela na CPU Xeon, sem criar arrays intermediários na RAM:

```python
from numba import njit, prange

@njit(parallel=True, fastmath=True, cache=True)
def _fused_sigmoid_border_batch(logits: np.ndarray, border_weight: float = 0.20) -> np.ndarray:
    """
    Recebe logits (B, C, H, W) e faz sigmoid + separação de borda em uma única passada
    paralela na CPU, sem criar arrays intermediários na RAM.
    Retorna (B, H, W) float32.
    """
    b, c, h, w = logits.shape
    out = np.empty((b, h, w), dtype=np.float32)
    for n in prange(b):
        for y in range(h):
            for x in range(w):
                v0 = logits[n, 0, y, x]
                if v0 < -30.0:
                    v0 = -30.0
                elif v0 > 30.0:
                    v0 = 30.0
                p_body = 1.0 / (1.0 + np.exp(-v0))

                if c >= 2:
                    v1 = logits[n, 1, y, x]
                    if v1 < -30.0:
                        v1 = -30.0
                    elif v1 > 30.0:
                        v1 = 30.0
                    p_border = 1.0 / (1.0 + np.exp(-v1))
                    val = p_body - border_weight * p_border
                    if val < 0.0:
                        val = 0.0
                    elif val > 1.0:
                        val = 1.0
                    out[n, y, x] = val
                else:
                    out[n, y, x] = p_body
    return out
```

---

## 2. Diagnóstico Atual (Pontos Fortes e Limitações)

### Pontos Fortes
* Excelente recorte em **telhados de cerâmica escuros/alaranjados** e padrão urbano brasileiro.
* Redução drástica de **vazamentos para sombras projetadas** após o fine-tuning com *hard negatives* (Precisão subiu para **92,21%**).
* Boa separação de casas coladas.

### Limitações Identificadas
1. **Telhados muito claros / estourados pelo sol (ex.: Rua do Sol):** O modelo ficou conservador em superfícies muito claras devido aos *hard negatives* de ruas/calçadas claras, deixando passar telhados esbranquiçados ou de fibrocimento claro.
2. **Domínio estrangeiro (ex.: telhados cinza-escuros *asphalt shingle*):** Como o treino é focado no padrão brasileiro, telhados norte-americanos/canadenses têm menor taxa de detecção.
3. **Sensibilidade ao `border_weight`:** Valores altos (como `0.85`) derrubam a probabilidade de telhados com confiança intermediária, cortando pedaços ou apagando telhados claros.

---

## 3. Plano de Ação Detalhado (Onde e Como Mudar)

### Fase 1: Ajustes Rápidos no Backend (Sem Retreinar)

> **Onde editar:** Arquivo do detector semântico no backend (ex.: `backend/app/services/detection/semantic_onnx.py` ou onde estiver definida a classe `SemanticOnnxRoofDetector`).

#### 1.1. Reduzir o `border_weight` (Peso da Borda)
* **O que fazer:** Reduzir o peso de `0.85` para **`0.20`** (ou `0.0` para testar apenas o canal principal).
* **Como mudar no método `_infer_batch`:**
  ```python
  # ANTES:
  return _fused_sigmoid_border_batch(np.ascontiguousarray(logits, dtype=np.float32), 0.85)

  # DEPOIS:
  return _fused_sigmoid_border_batch(np.ascontiguousarray(logits, dtype=np.float32), 0.20)
  ```
  *(Se estiver usando a versão sem Numba em `_infer_single`, troque `0.85` por `0.20` em `np.clip(prob_body - 0.20 * prob_border, 0.0, 1.0)`).*

#### 1.2. Ajustar o *Threshold* de Binarização
* **Onde procurar:** No pipeline de detecção (`backend/app/services/detection/pipeline.py` ou nos parâmetros padrão de configuração do detector onde o mapa de probabilidade é binarizado, ex.: `prob >= threshold` ou `confidence_threshold = 0.50`).
* **Como mudar:** Reduza o limiar de `0.50` para **`0.38` ou `0.40`**.
* **Por quê:** Como a precisão atual está em `92,2%`, baixar o limiar recupera telhados claros/estourados sem trazer de volta os falsos positivos de sombra.

#### 1.3. Filtro Opcional de Sombra Profunda (HSV)
* **Quando usar:** Apenas se, ao baixar o *threshold* para `0.38`, algum vazamento de sombra voltar a aparecer.
* **Onde mudar:** No final do método `predict_probability_tile` dentro de `SemanticOnnxRoofDetector`, logo antes do `return`:
  ```python
  prob_out = (
      cv2.resize(prob_small, (img_w, img_h), interpolation=cv2.INTER_LINEAR).astype(np.float32)
      if (img_h, img_w) != (target, target)
      else prob_small
  )
  # Atenua vazamento para sombras projetadas muito escuras (sem apagar telhados claros)
  hsv = cv2.cvtColor(tile_rgb, cv2.COLOR_RGB2HSV)
  deep_shadow = (hsv[:, :, 2] < 50) & (hsv[:, :, 1] < 90)
  prob_out[deep_shadow] *= 0.45
  return prob_out
  ```

#### 1.4. Aplicar e Testar no Servidor
Após salvar qualquer alteração acima, reinicie o worker:
```bash
cd ~/georoof-ai-develop
sudo docker compose restart worker
```
*(Se tiver alterado o `requirements.txt`, use `sudo docker compose up -d --build worker`).*

#### 1.5. (Opcional) Teste de Velocidade com Quantização INT8
* **Onde rodar:** Em uma célula extra no Google Colab (não precisa de GPU).
* **Como fazer:**
  ```python
  from onnxruntime.quantization import quantize_dynamic, QuantType

  fp32_path = "/content/drive/MyDrive/georoof_treino/georoof-semantic-v1.onnx"
  int8_path = "/content/drive/MyDrive/georoof_treino/georoof-semantic-v1-int8.onnx"

  quantize_dynamic(
      model_input=fp32_path,
      model_output=int8_path,
      weight_type=QuantType.QUInt8,
  )
  print("Modelo INT8 gerado com sucesso em:", int8_path)
  ```
* **Como validar:** Substitua temporariamente o `.onnx` em `./storage/models/` pelo INT8, reinicie o worker e compare o tempo nos logs e a qualidade visual na mesma imagem.

---

### Fase 2: Ciclo de *Active Learning* (2ª Rodada de Fine-Tuning)

Se os ajustes da Fase 1 ainda não recuperarem totalmente os telhados claros (como a fileira da Rua do Sol), execute este ciclo:

#### Passo 1: Rotulagem Cirúrgica no GeoRoof (Navegador)
1. Use o botão **Desenhar telhado** para marcar de **25 a 40 telhados claros/estourados pelo sol** e clique em **Aprovar**.
2. Aprove também telhados cinzas ou metálicos que tenham falhado.

#### Passo 2: Exportação do PostGIS e Compactação (No Servidor `servezin`)
```bash
cd ~/georoof-ai-develop
cp training/export_postgis_dataset.py storage/
sudo docker compose exec backend python /app/storage/export_postgis_dataset.py --output-dir /app/storage/custom_dataset
rm storage/export_postgis_dataset.py

cd ~/georoof-ai-develop/storage
sudo zip -r ~/custom_dataset.zip custom_dataset
sudo chown $USER:$USER ~/custom_dataset.zip
```

#### Passo 3: Transferir para o PC e Subir no Google Drive
No PowerShell do **seu PC** (troque `IP_DO_SERVEZIN` pelo IP do servidor):
```powershell
scp kleytinn@IP_DO_SERVEZIN:~/custom_dataset.zip "$env:USERPROFILE\Downloads\"
```
Depois, arraste `custom_dataset.zip` para a pasta **`Meu Drive/georoof_treino/`** no Google Drive (substituindo o antigo).

#### Passo 4: Preparar e Rodar no Google Colab (GPU T4)
1. Suba `download_datasets.py` e `train_semantic.py` na aba de Arquivos (📁) do Colab.
2. **Célula 1 (Drive + Dependências + Unzip):**
   ```python
   from google.colab import drive
   drive.mount('/content/drive')

   !pip install -q segmentation-models-pytorch albumentations onnx onnxruntime onnxscript rasterio opencv-python tqdm
   !rm -rf /content/custom /content/custom_dataset
   !unzip -q /content/drive/MyDrive/georoof_treino/custom_dataset.zip -d /content/
   !mv /content/custom_dataset /content/custom
   !ls /content/custom/train/images | wc -l
   ```
3. **Célula 2 (Base Brasileira):**
   ```bash
   !python download_datasets.py --output-dir /content/data
   ```
4. **Célula 3 (Patch `float16` para acelerar na T4):**
   ```python
   from pathlib import Path

   p = Path("train_semantic.py")
   code = p.read_text(encoding="utf-8")
   if "dtype=torch.bfloat16" in code:
       code = code.replace("dtype=torch.bfloat16", "dtype=torch.float16")
       code = code.replace(
           'scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.epochs, eta_min=1e-6)',
           'scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.epochs, eta_min=1e-6)\n    scaler = torch.amp.GradScaler("cuda")'
       )
       code = code.replace('(loss / accum_steps).backward()', 'scaler.scale(loss / accum_steps).backward()')
       code = code.replace(
           '                torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=2.0)\n                optimizer.step()',
           '                scaler.unscale_(optimizer)\n                torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=2.0)\n                scaler.step(optimizer)\n                scaler.update()'
       )
       p.write_text(code, encoding="utf-8")
       print("Atualizado para float16!")
   else:
       print("Já está em float16.")
   ```
5. **Célula 4 (Fine-Tuning curto — ~25 a 35 min):**
   ```bash
   !python train_semantic.py --data-dir /content/data --custom-dir /content/custom --custom-repeat 8 --epochs 8 --lr 1e-4 --batch-size 16 --workers 2 --img-size 512 --resume /content/drive/MyDrive/georoof_treino/runs/best.pt --export-onnx /content/drive/MyDrive/georoof_treino/georoof-semantic-v1.onnx
   ```

#### Passo 5: Deploy no Servidor
1. Baixe os **3 arquivos atualizados** do Google Drive (`georoof-semantic-v1.onnx`, `georoof-semantic-v1.onnx.data`, `georoof-semantic-v1.json`).
2. Substitua os antigos em `/home/kleytinn/georoof-ai-develop/storage/models/`.
3. Reinicie o worker: `sudo docker compose restart worker`.

---

### Fase 3: Melhorias de Médio Prazo (Escala e Generalização)

1. **Aumentar robustez a telhados estourados pelo sol (`training/train_semantic.py`):**
   * **Onde mudar:** Na função de *augmentations* do Albumentations (`A.Compose([...])` do treino).
   * **Como mudar:** Adicione ou intensifique `A.RandomBrightnessContrast(brightness_limit=0.30, contrast_limit=0.25, p=0.6)` para simular telhados muito claros/expostos ao sol forte.
2. **Dataset Híbrido (caso precise de telhados cinzas/estrangeiros):**
   * Combinar o `BSB-Aerial-Dataset` com uma amostra do **Inria Aerial** ou **AIRS** em um treino futuro.
3. **Batching de Tiles na Imagem Inteira (`backend/app/services/detection/pipeline.py`):**
   * Além do `batch=4` no TTA, agrupar de 4 a 8 tiles da imagem grande por vez antes de chamar `_infer_batch` para maximizar o uso dos núcleos da CPU Xeon.

---

## 4. Comandos Úteis de Operação e Monitoramento (Docker)

```bash
# Reiniciar apenas o worker após trocar o modelo .onnx ou editar código Python
sudo docker compose restart worker

# Reconstruir a imagem após alterar backend/requirements.txt (ex: Numba)
sudo docker compose up -d --build worker

# Acompanhar os logs em tempo real (carregamento do modelo, tempo da task, erros)
sudo docker compose logs -f --tail=50 worker

# Verificar se os 3 arquivos do modelo estão presentes e com tamanho correto
ls -lh ~/georoof-ai-develop/storage/models/
```

---

## 5. Checklist de Validação a Cada Novo Modelo

Antes de considerar uma nova versão pronta para produção, valide sempre nos mesmos 3 cenários:

* [ ] **Cenário 1 (Sombras inclinadas):** Verificar se não há vazamento de polígonos para a rua/calçada (ex.: Rua Grande / Rua das Mercês).
* [ ] **Cenário 2 (Telhados claros/estourados):** Verificar se telhados claros e de fibrocimento são detectados (ex.: Rua do Sol).
* [ ] **Cenário 3 (Casas coladas):** Verificar se edificações geminadas permanecem separadas sem perder área útil nas bordas.
* [ ] **Desempenho:** Conferir nos logs do `georoof-worker` o tempo total da task e ausência de erros de carregamento do ONNX/Numba.