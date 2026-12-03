# Instruções para Agentes — GeoRoof AI

Ao trabalhar neste repositório, siga obrigatoriamente estas regras:

1. **Fonte única de verdade do progresso:** leia o arquivo [ROADMAP.md](./ROADMAP.md) antes de iniciar qualquer desenvolvimento, refatoração ou teste.
2. **Siga a ordem das etapas:** avance respeitando as etapas definidas em `ROADMAP.md` (primeiro as etapas de desenvolvimento `D1`–`D7` e seus respectivos testes, seguindo a trilha completa `T1`–`T6`), salvo instrução explícita em contrário do usuário.
3. **Mantenha o `ROADMAP.md` sempre atualizado:**
   - Ao iniciar uma etapa, mude seu status para `🟡 Em andamento`.
   - Ao concluir tarefas, marque os checkboxes (`- [ ]` → `- [x]`).
   - Ao concluir uma etapa (atendendo aos Critérios de Conclusão / DoD), mude o status para `✅ Concluída`.
   - Sempre registre o avanço no topo da tabela **Registro de Progresso (Changelog)** em `ROADMAP.md`, indicando data, etapa, resumo, arquivos alterados e validação executada.
4. **Preserve o que funciona:** não remova ou quebre funcionalidades do MVP 0.1.0 (ingestão de GeoTIFF, validação de CRS, persistência PostGIS e mapa Leaflet) sem migração segura.
