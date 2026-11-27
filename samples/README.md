# Imagens GeoTIFF de Exemplo (`samples/`)

Esta pasta reúne os ortomosaicos e imagens GeoTIFF usados nos testes do **GeoRoof AI**, versionados via **Git LFS** para compartilhamento rápido com a equipe.

## Arquivos incluídos

| Arquivo | Origem / Região | Tamanho | Uso indicado |
| :--- | :--- | ---: | :--- |
| `alcantara_centro_historico_drone.tif` | Centro Histórico de Alcântara — MA (drone ~3 cm/px) | ~142 MB | Testes completos de visualização COG/XYZ, detecção de telhados por IA, AOIs e exportações |
| `canada_ortomosaico_drone.tif` | Ortomosaico aéreo (Canadá) | ~128 MB | Testes de detecção de telhados, AOIs e cálculo métrico em outro fuso UTM |
| `santa_luzia_do_tide_ma.tif` | Santa Luzia do Tide — MA (Sentinel-2 ~10 m/px) | ~1,2 MB | Teste de ingestão rápida e validação do bloqueio automático de GSD grosso (`> 1,0 m/px`) |

## Como baixar após clonar o repositório

Os arquivos grandes (`.tif` / `.tiff`) são armazenados via **Git LFS**. Se você acabou de clonar o repositório e os arquivos aparecerem pequenos (ponteiros LFS), execute:

```bash
git lfs install
git lfs pull
```

Depois, basta subir o GeoRoof AI (clicando duas vezes em `GeoRoof-Controle.bat` no Windows ou rodando `./georoof.sh`) e importar qualquer um destes arquivos pela interface web em `http://localhost:5173`.
