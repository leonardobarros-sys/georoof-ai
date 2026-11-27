#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

ensure_env() {
  if ! docker info >/dev/null 2>&1; then
    echo "[ERRO] O Docker nao esta em execucao. Inicie o Docker e tente novamente."
    return 1
  fi
  if [ ! -f ".env" ] && [ -f ".env.example" ]; then
    cp .env.example .env
    echo "[INFO] Arquivo .env criado automaticamente a partir de .env.example."
  fi
}

open_browser() {
  local url="http://localhost:5173"
  if command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$url" >/dev/null 2>&1 || true
  elif command -v open >/dev/null 2>&1; then
    open "$url" >/dev/null 2>&1 || true
  fi
}

cmd_start() {
  ensure_env
  echo "[INFO] Iniciando servicos do GeoRoof AI..."
  docker compose up -d
  echo "[OK] GeoRoof AI disponivel em http://localhost:5173 (API: http://localhost:8000/docs)"
}

cmd_stop() {
  ensure_env
  echo "[INFO] Parando servicos do GeoRoof AI (banco e imagens preservados)..."
  docker compose down
  echo "[OK] Servicos parados com seguranca."
}

cmd_restart() {
  ensure_env
  docker compose restart
}

cmd_build() {
  ensure_env
  docker compose up -d --build
}

cmd_status() {
  ensure_env
  docker compose ps
}

cmd_logs() {
  ensure_env
  docker compose logs -f --tail=50
}

if [ $# -gt 0 ]; then
  case "$1" in
    start)   cmd_start ;;
    stop)    cmd_stop ;;
    restart) cmd_restart ;;
    build)   cmd_build ;;
    status)  cmd_status ;;
    logs)    cmd_logs ;;
    *)
      echo "Uso: $0 [start|stop|restart|build|status|logs]"
      exit 1
      ;;
  esac
  exit 0
fi

while true; do
  clear || true
  echo "============================================================"
  echo "                 GeoRoof AI — Controle Rapido"
  echo "============================================================"
  echo
  echo "  [1] Iniciar GeoRoof AI (e abrir no navegador)"
  echo "  [2] Parar GeoRoof AI (mantem banco e imagens salvos)"
  echo "  [3] Reiniciar GeoRoof AI"
  echo "  [4] Reconstruir e Iniciar (usar apos git pull)"
  echo "  [5] Ver status dos containers"
  echo "  [6] Abrir GeoRoof AI no navegador"
  echo "  [7] Ver logs em tempo real (Ctrl+C para voltar)"
  echo "  [0] Sair"
  echo
  read -r -p "Escolha uma opcao [0-7]: " opcao
  case "$opcao" in
    1) cmd_start && open_browser; read -r -p "Pressione Enter para continuar..." _ ;;
    2) cmd_stop; read -r -p "Pressione Enter para continuar..." _ ;;
    3) cmd_restart; read -r -p "Pressione Enter para continuar..." _ ;;
    4) cmd_build && open_browser; read -r -p "Pressione Enter para continuar..." _ ;;
    5) cmd_status; read -r -p "Pressione Enter para continuar..." _ ;;
    6) open_browser ;;
    7) cmd_logs || true ;;
    0) exit 0 ;;
    *) echo "Opcao invalida."; sleep 1 ;;
  esac
done
