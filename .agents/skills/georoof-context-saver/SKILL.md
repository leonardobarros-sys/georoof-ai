---
name: georoof-context-saver
description: >-
  Use this skill at the start of any development, refactoring, or debugging task
  in GeoRoof AI to minimize token usage. Provides a compact architecture map,
  ROADMAP.md line index, and rules for using Context7 MCP and targeted reads.
---

# GeoRoof AI — Economia de Tokens e Contexto Enxuto

Siga este protocolo para evitar reler arquivos grandes repetidamente e reduzir o consumo de tokens em cada turno.

## 1. Leia o mapa antes de explorar o repositório
- Consulte primeiro [architecture-map.md](./references/architecture-map.md) para localizar rapidamente rotas, modelos PostGIS, serviços e arquivos do frontend sem fazer múltiplas buscas.
- Só abra arquivos completos quando for editá-los ou depurar lógica específica.

## 2. Leitura cirúrgica do `ROADMAP.md`
O arquivo `ROADMAP.md` é longo (>400 linhas). Em vez de lê-lo inteiro a cada tarefa:
1. Leia apenas a tabela **Visão Geral das Etapas** (linhas 54–78) para confirmar a etapa ativa.
2. Leia apenas o bloco da etapa ativa (ex.: Etapa D1 = linhas 82–115; D2 = linhas 116–140; D3 = linhas 142–164; D4 = linhas 166–199; D5 = linhas 201–230; D6 = linhas 232–280).
3. Ao finalizar, leia apenas o final do arquivo para atualizar o **Registro de Progresso (Changelog)**.

## 3. Use o MCP `context7` para documentação de bibliotecas
Antes de escrever código com APIs sujeitas a mudanças de versão, consulte o servidor MCP `context7` (`resolve-library-id` + `query-docs`) para evitar tentativa e erro:
- Backend: `fastapi`, `sqlalchemy`, `alembic`, `geoalchemy2`, `rasterio`, `rio-tiler`, `shapely`, `celery`
- Frontend: `react`, `react-leaflet`, `leaflet`, `vite`

## 4. Delegação e agrupamento
- Agrupe leituras e edições independentes em chamadas paralelas no mesmo turno.
- Para pesquisas amplas em muitos arquivos ou logs grandes, delegue ao subagente `research` para manter o contexto principal limpo.
