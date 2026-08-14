@echo on
title ERPForge Launcher [DEBUG]
cd /d %~dp0

if not exist "logs" mkdir logs
set LOGFILE=%~dp0logs\startup.log

echo( >> "%LOGFILE%"
echo ERPForge startup %DATE% %TIME% >> "%LOGFILE%"

echo(
echo  ============================================
echo   ERPForge ^| D365 to SAP CFIN, automated
echo  ============================================
echo(

REM ====================================================================
REM  PREFLIGHT: verify prerequisites BEFORE creating the venv or installing
REM  anything. If a required tool is missing, print how to fix it and exit
REM  WITHOUT touching backend\.venv. Uses goto labels (no parenthesized-if).
REM ====================================================================
echo  Checking prerequisites...
echo [%TIME%] Preflight start >> "%LOGFILE%"
set "PREFLIGHT_OK=1"

REM ----- Python present? -----
python --version >nul 2>&1
if errorlevel 1 goto NO_PYTHON
goto CHECK_PYVER

:NO_PYTHON
echo(
echo   [X] Python not found on PATH.
echo       Install Python 3.11 or 3.13 from https://python.org/downloads
echo       During install, TICK "Add Python to PATH", then reopen this window.
echo [%TIME%] MISSING: python >> "%LOGFILE%"
set "PREFLIGHT_OK=0"
goto CHECK_NODE

:CHECK_PYVER
REM Capture "Major.Minor" from python --version (e.g. 3.11)
for /f "tokens=2" %%v in ('python --version 2^>^&1') do set "PYVER=%%v"
for /f "tokens=1,2 delims=." %%a in ("%PYVER%") do (set "PYMAJ=%%a" & set "PYMIN=%%b")
echo   [OK] Python %PYVER% found
echo [%TIME%] python %PYVER% >> "%LOGFILE%"
REM Require Python 3.x, minor 11+ . Block very old versions.
if not "%PYMAJ%"=="3" goto BAD_PYVER
if %PYMIN% LSS 11 goto BAD_PYVER
goto CHECK_NODE

:BAD_PYVER
echo   [X] Python %PYVER% is not supported. Use Python 3.11 or 3.13.
echo [%TIME%] BAD python version %PYVER% >> "%LOGFILE%"
set "PREFLIGHT_OK=0"

:CHECK_NODE
REM ----- Node / npm present? -----
call npm --version >nul 2>&1
if errorlevel 1 goto NO_NODE
for /f "delims=" %%n in ('call npm --version 2^>nul') do set "NPMVER=%%n"
echo   [OK] Node/npm %NPMVER% found
echo [%TIME%] npm %NPMVER% >> "%LOGFILE%"
goto CHECK_OLLAMA

:NO_NODE
echo(
echo   [X] Node.js / npm not found on PATH.
echo       Install Node.js 20 LTS or later from https://nodejs.org
echo       Reopen this window afterward so PATH updates take effect.
echo [%TIME%] MISSING: npm >> "%LOGFILE%"
set "PREFLIGHT_OK=0"

:CHECK_OLLAMA
REM ----- Ollama present? (needed at run time, warn if missing) -----
where ollama >nul 2>&1
if errorlevel 1 goto NO_OLLAMA
echo   [OK] Ollama found
echo [%TIME%] ollama present >> "%LOGFILE%"
goto CHECK_ODBC

:NO_OLLAMA
echo(
echo   [!] Ollama not found on PATH (needed to run the LLM).
echo       Install from https://ollama.com/download then run:
echo           ollama pull qwen2.5-coder:7b
echo       (You can finish setup now and install Ollama before generating.)
echo [%TIME%] WARNING: ollama missing >> "%LOGFILE%"
REM Ollama is a run-time need, not an install-time one: warn, do not block.

:CHECK_ODBC
REM ----- ODBC Driver 18 for SQL Server? (best-effort, warn only) -----
reg query "HKLM\SOFTWARE\ODBC\ODBCINST.INI\ODBC Driver 18 for SQL Server" >nul 2>&1
if errorlevel 1 goto NO_ODBC
echo   [OK] ODBC Driver 18 for SQL Server found
goto PREFLIGHT_DONE

:NO_ODBC
echo(
echo   [!] ODBC Driver 18 for SQL Server not detected (needed for the DB).
echo       Install: https://learn.microsoft.com/sql/connect/odbc/download-odbc-driver-for-sql-server
echo [%TIME%] WARNING: ODBC driver 18 missing >> "%LOGFILE%"
REM Warn only - some setups register the driver differently.

:PREFLIGHT_DONE
if "%PREFLIGHT_OK%"=="1" goto PREFLIGHT_PASS
echo(
echo  ============================================
echo   SETUP INCOMPLETE - required tools are missing (see [X] above).
echo   Fix those, reopen this window, and run start.bat again.
echo   Nothing was installed; your venv was not touched.
echo  ============================================
echo(
echo [%TIME%] Preflight FAILED - aborting before venv >> "%LOGFILE%"
pause
exit /b 1

:PREFLIGHT_PASS
echo   All required prerequisites present.
echo [%TIME%] Preflight passed >> "%LOGFILE%"
echo(

echo [TRACE 1] entering venv step
REM -- Step 1: venv -----------------------------------------------------
if not exist "backend\.venv\Scripts\python.exe" (
    echo  [1/4] Creating Python virtual environment
    echo [%TIME%] Creating venv >> "%LOGFILE%"
    python -m venv backend\.venv >> "%LOGFILE%" 2>&1
    if not exist "backend\.venv\Scripts\python.exe" (
        echo(
        echo  ERROR: venv creation failed
        echo  Install Python 3.11 or later from https://python.org
        echo  Check logs\startup.log for details
        echo [%TIME%] FAILED: venv >> "%LOGFILE%"
        echo(
        pause
        exit /b 1
    )
    echo [%TIME%] OK: venv created >> "%LOGFILE%"
    echo  [1/4] Virtual environment created
) else (
    echo  [1/4] Python venv OK
    echo [%TIME%] OK: venv exists >> "%LOGFILE%"
)

REM Verify pip module is actually usable inside the venv (catches broken venvs)
backend\.venv\Scripts\python -m pip --version >nul 2>&1
if errorlevel 1 (
    echo  [1/4] venv exists but pip is broken - recreating venv
    echo [%TIME%] pip broken, recreating venv >> "%LOGFILE%"
    rmdir /s /q backend\.venv
    python -m venv backend\.venv >> "%LOGFILE%" 2>&1
    if not exist "backend\.venv\Scripts\python.exe" (
        echo(
        echo  ERROR: venv recreation failed
        echo  Check logs\startup.log for details
        echo(
        pause
        exit /b 1
    )
    echo [%TIME%] OK: venv recreated >> "%LOGFILE%"
)

echo [TRACE 2] entering pip step
REM -- Step 2: pip ------------------------------------------------------
if not exist "backend\.venv\Lib\site-packages\fastapi" (
    echo  [2/4] Installing Python packages - first run takes 2 minutes
    echo [%TIME%] Running pip install >> "%LOGFILE%"
    backend\.venv\Scripts\python -m pip install --upgrade pip >> "%LOGFILE%" 2>&1
    backend\.venv\Scripts\python -m pip install -r backend\requirements.txt >> "%LOGFILE%" 2>&1
    if not exist "backend\.venv\Lib\site-packages\fastapi" (
        echo(
        echo  ERROR: pip install failed
        echo  Check logs\startup.log for details
        echo [%TIME%] FAILED: pip install >> "%LOGFILE%"
        echo(
        pause
        exit /b 1
    )
    echo [%TIME%] OK: pip install done >> "%LOGFILE%"
    echo  [2/4] Python packages installed
) else (
    echo  [2/4] Python packages OK
    echo [%TIME%] OK: packages exist >> "%LOGFILE%"
)

echo [TRACE 3] entering npm step
REM -- Step 3: npm ------------------------------------------------------
if not exist "frontend\node_modules\vite" (
    echo  [3/4] Installing frontend packages - first run takes 1 minute
    echo [%TIME%] Running npm install >> "%LOGFILE%"
    cd frontend
    npm install >> "%LOGFILE%" 2>&1
    cd ..
    if not exist "frontend\node_modules\vite" (
        echo(
        echo  ERROR: npm install failed
        echo  Install Node.js 20 or later from https://nodejs.org
        echo  Check logs\startup.log for details
        echo [%TIME%] FAILED: npm install >> "%LOGFILE%"
        echo(
        pause
        exit /b 1
    )
    echo [%TIME%] OK: npm install done >> "%LOGFILE%"
    echo  [3/4] Frontend packages installed
) else (
    echo  [3/4] Frontend packages OK
    echo [%TIME%] OK: node_modules exist >> "%LOGFILE%"
)

echo [TRACE 4] entering env step
REM -- Step 4: .env (uses GOTO labels; no parenthesized IF, no "(" pitfalls) --

REM Use a variable for the path so the bare "\.env" never hits IF EXIST directly
set "ENVFILE=backend\.env"

if exist "%ENVFILE%" goto ENV_EXISTS

REM .env is missing -> create from template, then tell the user what to do
copy "backend\.env.example" "%ENVFILE%" >nul
echo [%TIME%] NOTICE: created .env from template >> "%LOGFILE%"
echo(
echo   ACTION REQUIRED
echo   backend\.env was created from the template.
echo   The LLM defaults to Ollama - local, no API key needed.
echo   Make sure Ollama is running and the model is pulled:
echo       ollama pull qwen2.5-coder:3b
echo   Then fill in these database values and run start.bat again:
echo(
echo     DB_SERVER   = your SQL Server IP or hostname
echo     DB_DATABASE = your D365 database name
echo     DB_USER     = your SQL login
echo     DB_PASSWORD = your SQL password
echo(
pause
exit /b 0

:ENV_EXISTS
echo   [4/4] Checking .env
REM findstr sets errorlevel 0 if the placeholder is still present.
findstr /c:"your-sql-server-hostname-or-ip" "%ENVFILE%" >nul 2>&1
if errorlevel 1 goto ENV_OK

echo [%TIME%] NOTICE: DB_SERVER is placeholder >> "%LOGFILE%"
echo(
echo   ACTION REQUIRED
echo   DB_SERVER in backend\.env is still the placeholder value.
echo   Open backend\.env and fill in your SQL Server connection details.
echo(
pause
exit /b 0

:ENV_OK
echo   [4/4] .env OK
echo [%TIME%] OK: .env configured >> "%LOGFILE%"

echo [TRACE 5] entering launch step
REM -- Launch ------------------------------------------------------------
echo(
echo  Starting servers
echo [%TIME%] Launching backend >> "%LOGFILE%"

start "ERPForge Backend" cmd /k "title ERPForge Backend && cd /d %~dp0 && backend\.venv\Scripts\python -m uvicorn backend.main:app --reload --port 8000"

timeout /t 5 /nobreak >nul

echo [%TIME%] Launching frontend >> "%LOGFILE%"
start "ERPForge Frontend" cmd /k "title ERPForge Frontend && cd /d "%~dp0frontend" && npm run dev"

echo [%TIME%] Both servers launched >> "%LOGFILE%"

echo(
echo  ============================================
echo   READY
echo(
echo   Open this in your browser:
echo   http://localhost:5173
echo(
echo   Backend health check:
echo   http://localhost:8000/api/healthz
echo(
echo   Logs:
echo   logs\startup.log
echo   backend\logs\app.log
echo  ============================================
echo(
pause