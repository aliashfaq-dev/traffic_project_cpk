@echo off
setlocal

set "PG_BIN=%~dp0bin"
set "PG_DATA=%~dp0pgdata"
set "CONFIG_FILE=%~dp0db_config.env"

if /i "%~1"=="--check" goto :check
if /i "%~1"=="--stop" goto :stop

if not exist "%PG_BIN%\initdb.exe" goto :missing_binaries
if not exist "%PG_BIN%\pg_ctl.exe" goto :missing_binaries
if not exist "%PG_BIN%\pg_isready.exe" goto :missing_binaries
if not exist "%PG_BIN%\psql.exe" goto :missing_binaries
if not exist "%CONFIG_FILE%" (
    echo [ERROR] db_config.env is missing. Copy it with the project configuration.
    exit /b 1
)

for /f "usebackq tokens=1,* delims==" %%A in ("%CONFIG_FILE%") do (
    if "%%A"=="DB_HOST" set "DB_HOST=%%B"
    if "%%A"=="DB_PORT" set "DB_PORT=%%B"
    if "%%A"=="DB_NAME" set "DB_NAME=%%B"
    if "%%A"=="DB_USER" set "DB_USER=%%B"
    if "%%A"=="DB_PASS" set "DB_PASS=%%B"
)

if not defined DB_HOST set "DB_HOST=127.0.0.1"
if not defined DB_PORT set "DB_PORT=5433"
if not defined DB_USER set "DB_USER=postgres"
if not defined DB_NAME goto :invalid_config
if not defined DB_PASS goto :invalid_config

powershell.exe -NoProfile -Command "$p=0; if (-not [int]::TryParse($env:DB_PORT,[ref]$p) -or $p -lt 1024 -or $p -gt 65535) { exit 1 }; if ($env:DB_HOST -notin @('localhost','127.0.0.1','::1')) { exit 1 }; if ($env:DB_NAME -notmatch '^[a-z_][a-z0-9_]{0,62}$') { exit 1 }; if ($env:DB_USER -notmatch '^[a-z_][a-z0-9_]{0,62}$') { exit 1 }"
if errorlevel 1 goto :invalid_config

if not exist "%PG_DATA%\PG_VERSION" goto :initialize
goto :start

:initialize
if exist "%PG_DATA%" (
    echo [ERROR] pgdata exists but is not an initialized cluster.
    echo Inspect it manually. This script will not delete or overwrite it.
    exit /b 1
)
"%PG_BIN%\pg_isready.exe" -h "%DB_HOST%" -p "%DB_PORT%" -t 1 >nul 2>nul
if not errorlevel 1 (
    echo [ERROR] Port %DB_PORT% is already accepting PostgreSQL connections.
    echo The existing server was not changed. Update db_config.env to use a free port.
    exit /b 1
)

set "PG_PW_FILE=%TEMP%\pgsql-init-%RANDOM%-%RANDOM%.txt"
powershell.exe -NoProfile -Command "[IO.File]::WriteAllText($env:PG_PW_FILE, $env:DB_PASS + [Environment]::NewLine)"
if errorlevel 1 (
    echo [ERROR] Could not prepare the temporary PostgreSQL password file.
    exit /b 1
)

echo [SETUP] Initializing the portable PostgreSQL database...
"%PG_BIN%\initdb.exe" -D "%PG_DATA%" -U "%DB_USER%" -A scram-sha-256 --pwfile="%PG_PW_FILE%" -E UTF8
set "INIT_RESULT=%ERRORLEVEL%"
del "%PG_PW_FILE%" >nul 2>&1
if not "%INIT_RESULT%"=="0" (
    echo [ERROR] PostgreSQL initialization failed. Existing files were not deleted.
    exit /b 1
)

"%PG_BIN%\pg_ctl.exe" -D "%PG_DATA%" -l "%~dp0postgres.log" -o "-h %DB_HOST% -p %DB_PORT%" -w start
if errorlevel 1 goto :start_failed
set "PGPASSWORD=%DB_PASS%"
"%PG_BIN%\psql.exe" -h "%DB_HOST%" -p "%DB_PORT%" -U "%DB_USER%" -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE %DB_NAME%;"
set "CREATE_RESULT=%ERRORLEVEL%"
if not "%CREATE_RESULT%"=="0" goto :create_failed
"%PG_BIN%\pg_ctl.exe" -D "%PG_DATA%" -m fast -w stop
if errorlevel 1 (
    echo [ERROR] Database was created, but the temporary server did not stop cleanly.
    exit /b 1
)

:start
"%PG_BIN%\pg_ctl.exe" -D "%PG_DATA%" status >nul 2>nul
if not errorlevel 1 goto :verify_server
"%PG_BIN%\pg_isready.exe" -h "%DB_HOST%" -p "%DB_PORT%" -t 1 >nul 2>nul
if not errorlevel 1 (
    echo [ERROR] Port %DB_PORT% is occupied by another PostgreSQL server.
    echo The portable cluster was not started or stopped.
    exit /b 1
)
echo [START] Starting the portable PostgreSQL server...
"%PG_BIN%\pg_ctl.exe" -D "%PG_DATA%" -l "%~dp0postgres.log" -o "-h %DB_HOST% -p %DB_PORT%" -w start
if errorlevel 1 goto :start_failed

:verify_server
"%PG_BIN%\pg_isready.exe" -h "%DB_HOST%" -p "%DB_PORT%" -t 5
if errorlevel 1 (
    echo [ERROR] PostgreSQL is not accepting connections at the configured address.
    exit /b 1
)
echo [OK] Portable PostgreSQL is running.
echo Database: %DB_NAME%  Host: %DB_HOST%  Port: %DB_PORT%
echo Credentials are stored in db_config.env and are not printed.
exit /b 0

:stop
if not exist "%PG_BIN%\pg_ctl.exe" goto :missing_binaries
if not exist "%PG_DATA%\PG_VERSION" (
    echo [INFO] No initialized portable database exists.
    exit /b 0
)
"%PG_BIN%\pg_ctl.exe" -D "%PG_DATA%" -m fast -w stop
if errorlevel 1 (
    echo [ERROR] Could not stop the portable PostgreSQL server.
    exit /b 1
)
echo [OK] Portable PostgreSQL stopped cleanly.
exit /b 0

:check
if not exist "%PG_BIN%\initdb.exe" goto :missing_binaries
if not exist "%PG_BIN%\pg_ctl.exe" goto :missing_binaries
if not exist "%PG_BIN%\pg_isready.exe" goto :missing_binaries
if not exist "%PG_BIN%\psql.exe" goto :missing_binaries
echo [OK] PostgreSQL binaries and script paths are valid.
if exist "%CONFIG_FILE%" (
    echo [OK] Portable database configuration is present.
) else (
    echo [ERROR] db_config.env is missing.
    exit /b 1
)
if exist "%PG_DATA%\PG_VERSION" (
    echo [INFO] An initialized portable database exists.
) else (
    echo [INFO] No portable database exists yet; the next run will initialize it.
)
exit /b 0

:missing_binaries
echo [ERROR] PostgreSQL binaries were not found in "%PG_BIN%".
exit /b 1

:invalid_config
echo [ERROR] db_config.env is incomplete or invalid.
exit /b 1

:start_failed
echo [ERROR] PostgreSQL failed to start. Check postgres.log.
exit /b 1

:create_failed
"%PG_BIN%\pg_ctl.exe" -D "%PG_DATA%" -m fast -w stop
echo [ERROR] Database creation failed. The initialized data directory was preserved.
exit /b 1
