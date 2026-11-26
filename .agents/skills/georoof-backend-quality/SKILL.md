---
name: georoof-backend-quality
description: >-
  Use this skill when developing FastAPI endpoints, SQLAlchemy/GeoAlchemy2
  models, Alembic migrations, automated tests, or validating the Definition of
  Done (DoD) for any stage of the GeoRoof AI ROADMAP.md.
---

# GeoRoof AI — Qualidade de Backend, Migrações e DoD

## 1. Banco de Dados e Migrações (Alembic + GeoAlchemy2)
- Toda alteração de schema deve passar por migração versionada no **Alembic** (não dependa de `Base.metadata.create_all()`).
- Ao criar migrações com colunas espaciais (`Geometry`), garanta que o `env.py` do Alembic importe `geoalchemy2` e trate corretamente índices espaciais.
- Use timestamps *timezone-aware* (`datetime.now(timezone.utc)`) em vez de `datetime.utcnow()`.

## 2. Contratos FastAPI e Pydantic
- Declare `response_model` explícito em todas as rotas para manter o OpenAPI/Swagger fiel ao contrato.
- Valide entradas e retorne erros HTTP claros e acionáveis (`400`/`422` para GeoTIFF inválido ou sem CRS, `404` para recurso inexistente, `409` para conflitos).
- Evite acoplar lógica pesada de geoprocessamento ou IA diretamente nas rotas; isole em `backend/app/services/`.

## 3. Frontend e Integração
- Use `import.meta.env.VITE_API_URL` (com fallback para `http://localhost:8000/api`) em vez de URLs fixas.
- Mantenha componentes pequenos e tipados em `frontend/src/components/` e chamadas HTTP centralizadas em `frontend/src/services/api.ts`.

## 4. Checklist de Validação (DoD) antes de concluir uma etapa
1. **Backend:** Migrações aplicam do zero (`alembic upgrade head`) e testes unitários/integração (`pytest`) passam.
2. **Frontend:** Build de produção e checagem de tipos (`npm run build`) passam sem erros.
3. **Documentação viva:** Atualize checkboxes, status da etapa e adicione uma nova linha no topo do **Registro de Progresso (Changelog)** em `ROADMAP.md`.
4. **Mapa de arquitetura:** Se criou novos arquivos/rotas/tabelas, atualize `.agents/skills/georoof-context-saver/references/architecture-map.md`.
