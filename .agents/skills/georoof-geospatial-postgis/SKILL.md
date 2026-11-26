---
name: georoof-geospatial-postgis
description: >-
  Use this skill when implementing or modifying geospatial logic, PostGIS
  schemas/queries, GeoTIFF/COG processing, XYZ tile serving, roof polygon
  detection, area calculations, or temporal change detection in GeoRoof AI.
---

# GeoRoof AI — Padrões de Geoprocessamento e PostGIS

## 1. Sistemas de Referência (CRS) e Métricas
- **Armazenamento vetorial no PostGIS:** Padronize geometrias (`footprint`, `roof_polygons`, `aois`) em `EPSG:4326` (`SRID 4326`) com índice espacial `GIST`.
- **Cálculo de área e perímetro (`area_m2`, `perimeter_m`):** Nunca calcule área diretamente em graus (`EPSG:4326`). Use projeção métrica UTM compatível com a imagem ou `ST_Area(geometry::geography)` / `ST_Perimeter(geometry::geography)` como fallback preciso.
- **Validação topológica:** Sempre valide geometrias antes de persistir ou cruzar (`ST_MakeValid` no PostGIS ou `buffer(0)` / `shapely.make_valid` em Python).

## 2. Processamento de Rasters Grandes (>2 GB)
- **Tipo de coluna:** Use `BigInteger` para `file_size_bytes` (nunca `Integer` de 32 bits).
- **Preservação do original:** Nunca sobrescreva o GeoTIFF original enviado pelo usuário. Salve derivados (COG, overviews, previews) em `./storage/derived/{image_id}/`.
- **Baixo uso de RAM:** Em inferência de IA ou leitura de ortomosaicos grandes, leia o raster em janelas deslizantes (`rasterio` `Window` com sobreposição) em vez de carregar a imagem inteira em memória.
- **Renderização RGB limpa:** Trate imagens 16-bit, multibanda (>3 bandas) e valores `nodata` (canal alpha/transparência) ao gerar COGs, previews e tiles XYZ.

## 3. Integridade de Storage
- Ao excluir uma imagem (`DELETE /api/images/{id}`) ou um projeto (`DELETE /api/projects/{id}`), remova também os arquivos físicos originais e o diretório `./storage/derived/{image_id}/` para não deixar arquivos órfãos.
- Em comparações temporais (`T1` vs `T2`), recorte sempre pela zona de interseção comum (`ST_Intersection(footprint_t1, footprint_t2)`) para evitar falsos positivos fora da área sobreposta.
