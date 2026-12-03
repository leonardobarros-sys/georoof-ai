@echo off
setlocal enabledelayedexpansion
title GeoRoof AI - Painel de Controle

cd /d "%~dp0"

:: Suporte opcional a argumentos diretos: start | stop | restart | build | status | logs
if /i "%~1"=="start" goto :CLI_START
if /i "%~1"=="stop" goto :CLI_STOP
if /i "%~1"=="restart" goto :CLI_RESTART
if /i "%~1"=="build" goto :CLI_BUILD
if /i "%~1"=="status" goto :CLI_STATUS
if /i "%~1"=="logs" goto :CLI_LOGS

:MENU
cls
echo ============================================================
echo                  GeoRoof AI - Controle Rapido
echo ============================================================
echo.
call :SHOW_QUICK_STATUS
echo.
echo   [1] Iniciar GeoRoof AI (e abrir no navegador)
echo   [2] Parar GeoRoof AI (mantem banco e imagens salvos)
echo   [3] Reiniciar GeoRoof AI
echo   [4] Reconstruir e Iniciar (usar apos git pull)
echo   [5] Ver status detalhado dos containers
echo   [6] Abrir GeoRoof AI no navegador
echo   [7] Ver logs em tempo real (Ctrl+C para voltar)
echo   [0] Sair
echo.
echo ============================================================
set "OPCAO="
set /p "OPCAO=Escolha uma opcao [0-7]: "

if "%OPCAO%"=="1" goto :DO_START
if "%OPCAO%"=="2" goto :DO_STOP
if "%OPCAO%"=="3" goto :DO_RESTART
if "%OPCAO%"=="4" goto :DO_BUILD
if "%OPCAO%"=="5" goto :DO_STATUS
if "%OPCAO%"=="6" goto :DO_OPEN
if "%OPCAO%"=="7" goto :DO_LOGS
if "%OPCAO%"=="0" goto :END

echo.
echo Opcao invalida. Tente novamente.
timeout /t 2 >nul
goto :MENU

:CHECK_DOCKER
docker info >nul 2>&1
if errorlevel 1 (
    echo.
    echo [ERRO] O Docker Desktop nao parece estar em execucao.
    echo        Abra o Docker Desktop, aguarde iniciar e tente novamente.
    echo.
    exit /b 1
)
if not exist ".env" (
    if exist ".env.example" (
        copy /y ".env.example" ".env" >nul
        echo [INFO] Arquivo .env criado automaticamente a partir de .env.example.
    )
)
exit /b 0

:WAIT_FOR_APP
set "WAITED_SECONDS=0"
echo [INFO] Aguardando o frontend e a API ficarem prontos (limite: 180 segundos)...

:WAIT_FOR_APP_LOOP
powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue'; try { $frontend = Invoke-WebRequest -UseBasicParsing -Uri 'http://localhost:5173' -TimeoutSec 5; $api = Invoke-WebRequest -UseBasicParsing -Uri 'http://localhost:8000/api/health' -TimeoutSec 5; if ($frontend.StatusCode -eq 200 -and $api.StatusCode -eq 200) { exit 0 }; exit 1 } catch { exit 1 }" >nul 2>&1
if not errorlevel 1 (
    echo [OK] Frontend e API estao respondendo.
    exit /b 0
)
if !WAITED_SECONDS! GEQ 180 (
    echo [ERRO] Frontend e/ou API nao responderam dentro do tempo limite.
    exit /b 1
)
timeout /t 5 /nobreak >nul
set /a WAITED_SECONDS+=5
goto :WAIT_FOR_APP_LOOP

:REPORT_STARTUP_FAILURE
echo.
echo [ERRO] Nao foi possivel iniciar ou validar o GeoRoof AI. Status e logs recentes:
docker compose ps
docker compose logs --tail=50
exit /b 0

:SHOW_QUICK_STATUS
docker info >nul 2>&1
if errorlevel 1 (
    echo   Status do Docker: PARADO / INDISPONIVEL
    exit /b 0
)
set "RUNNING_COUNT=0"
for /f "delims=" %%i in ('docker compose ps --status running --services 2^>nul') do (
    set /a RUNNING_COUNT+=1
)
if !RUNNING_COUNT! GEQ 5 (
    echo   Status do projeto: RODANDO ^(!RUNNING_COUNT!/5 servicos ativos^) - http://localhost:5173
) else if !RUNNING_COUNT! GTR 0 (
    echo   Status do projeto: PARCIAL ^(!RUNNING_COUNT!/5 servicos ativos^)
) else (
    echo   Status do projeto: PARADO
)
exit /b 0

:DO_START
echo.
call :CHECK_DOCKER || (pause & goto :MENU)
echo [INFO] Iniciando servicos do GeoRoof AI...
docker compose up -d
if errorlevel 1 (
    call :REPORT_STARTUP_FAILURE
    pause
    goto :MENU
)
call :WAIT_FOR_APP
if errorlevel 1 (
    call :REPORT_STARTUP_FAILURE
    pause
    goto :MENU
)
echo [OK] GeoRoof AI iniciado! Abrindo http://localhost:5173 ...
start "" "http://localhost:5173"
echo.
pause
goto :MENU

:DO_STOP
echo.
call :CHECK_DOCKER || (pause & goto :MENU)
echo [INFO] Parando servicos do GeoRoof AI (seus dados e imagens serao mantidos)...
docker compose down
if errorlevel 1 (
    echo [ERRO] Falha ao parar os containers.
) else (
    echo [OK] Todos os servicos do GeoRoof AI foram parados com seguranca.
)
echo.
pause
goto :MENU

:DO_RESTART
echo.
call :CHECK_DOCKER || (pause & goto :MENU)
echo [INFO] Reiniciando servicos do GeoRoof AI...
docker compose restart
if errorlevel 1 (
    echo [ERRO] Falha ao reiniciar os servicos.
) else (
    echo [OK] Servicos reiniciados.
)
echo.
pause
goto :MENU

:DO_BUILD
echo.
call :CHECK_DOCKER || (pause & goto :MENU)
echo [INFO] Reconstruindo imagens Docker e iniciando o GeoRoof AI...
docker compose up -d --build
if errorlevel 1 (
    call :REPORT_STARTUP_FAILURE
) else (
    call :WAIT_FOR_APP
    if errorlevel 1 (
        call :REPORT_STARTUP_FAILURE
    ) else (
        echo [OK] Build concluido e projeto iniciado em http://localhost:5173
        start "" "http://localhost:5173"
    )
)
echo.
pause
goto :MENU

:DO_STATUS
echo.
call :CHECK_DOCKER || (pause & goto :MENU)
docker compose ps
echo.
pause
goto :MENU

:DO_OPEN
start "" "http://localhost:5173"
goto :MENU

:DO_LOGS
echo.
call :CHECK_DOCKER || (pause & goto :MENU)
echo [INFO] Exibindo logs recentes (pressione Ctrl+C para voltar ao menu)...
echo.
docker compose logs -f --tail=50
goto :MENU

:CLI_START
call :CHECK_DOCKER || exit /b 1
docker compose up -d
if errorlevel 1 goto :CLI_START_FAILED
call :WAIT_FOR_APP
if errorlevel 1 goto :CLI_START_FAILED
echo [OK] GeoRoof AI disponivel em http://localhost:5173 (API: http://localhost:8000)
exit /b 0

:CLI_START_FAILED
call :REPORT_STARTUP_FAILURE
exit /b 1

:CLI_STOP
call :CHECK_DOCKER || exit /b 1
docker compose down
exit /b %errorlevel%

:CLI_RESTART
call :CHECK_DOCKER || exit /b 1
docker compose restart
exit /b %errorlevel%

:CLI_BUILD
call :CHECK_DOCKER || exit /b 1
docker compose up -d --build
if errorlevel 1 goto :CLI_BUILD_FAILED
call :WAIT_FOR_APP
if errorlevel 1 goto :CLI_BUILD_FAILED
echo [OK] Build concluido. GeoRoof AI disponivel em http://localhost:5173
exit /b 0

:CLI_BUILD_FAILED
call :REPORT_STARTUP_FAILURE
exit /b 1

:CLI_STATUS
call :CHECK_DOCKER || exit /b 1
docker compose ps
exit /b %errorlevel%

:CLI_LOGS
call :CHECK_DOCKER || exit /b 1
docker compose logs -f --tail=50
exit /b %errorlevel%

:END
echo.
echo Ate logo!
timeout /t 1 >nul
exit /b 0
