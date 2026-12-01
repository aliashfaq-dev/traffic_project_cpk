@echo off
setlocal
cd /d "%~dp0"

set "INSTALL_ONLY=0"
if /I "%~1"=="--install-only" set "INSTALL_ONLY=1"

set "PY_CMD="
for %%V in (3.12 3.11 3.13 3.10) do (
    py -%%V --version >nul 2>&1
    if not errorlevel 1 (
        set "PY_CMD=py -%%V"
        goto :python_found
    )
)

python --version >nul 2>&1
if not errorlevel 1 set "PY_CMD=python"

if not defined PY_CMD (
    echo [ERROR] Python 3.10 or newer is required.
    exit /b 1
)

:python_found
%PY_CMD% -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.10 or newer is required.
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    if "%CPK_SKIP_SETUP%"=="1" (
        echo [ERROR] Pipeline 2 is not installed. Run install.bat from the project root first.
        exit /b 1
    )
    echo [SETUP] Creating the Pipeline 2 Python environment...
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Could not create .venv.
        exit /b 1
    )
)

set "PYTHON=%CD%\.venv\Scripts\python.exe"
"%PYTHON%" --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] The existing Pipeline 2 .venv is not usable on this PC.
    exit /b 1
)

if "%CPK_SKIP_SETUP%"=="1" (
    "%PYTHON%" -c "import torch, torchvision, timm, PIL, ultralytics, psycopg" >nul 2>&1
    if errorlevel 1 (
        echo [ERROR] Pipeline 2 dependencies are missing. Run install.bat from the project root.
        exit /b 1
    )
) else if "%INSTALL_ONLY%"=="1" (
    echo [SETUP] Installing Pipeline 2 requirements...
    "%PYTHON%" -m pip install --disable-pip-version-check -r requirements.txt --prefer-binary --no-input
    if errorlevel 1 (
        echo [ERROR] Pipeline 2 dependency installation failed.
        exit /b 1
    )
) else (
    "%PYTHON%" -c "import torch, torchvision, timm, PIL, ultralytics, psycopg" >nul 2>&1
    if errorlevel 1 (
        echo [SETUP] Installing Pipeline 2 requirements...
        "%PYTHON%" -m pip install --disable-pip-version-check -r requirements.txt --prefer-binary --no-input
        if errorlevel 1 (
            echo [ERROR] Pipeline 2 dependency installation failed.
            exit /b 1
        )
    )
)

"%PYTHON%" -c "import torch, torchvision, timm, PIL, ultralytics, psycopg" >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Pipeline 2 dependencies are still unavailable after setup.
    exit /b 1
)

set "HAS_NVIDIA=0"
where nvidia-smi >nul 2>&1
if not errorlevel 1 (
    nvidia-smi -L >nul 2>&1
    if not errorlevel 1 set "HAS_NVIDIA=1"
)

"%PYTHON%" -c "import torch; raise SystemExit(0 if torch.cuda.is_available() else 1)" >nul 2>&1
if not errorlevel 1 goto :gpu_ready
if "%HAS_NVIDIA%"=="0" goto :cpu_ready

echo [GPU] NVIDIA hardware detected. Installing CUDA-enabled PyTorch...
if "%CPK_SKIP_SETUP%"=="1" goto :cpu_ready
"%PYTHON%" -m pip install --upgrade "torch==2.15.0" "torchvision==0.29.2" --index-url https://download.pytorch.org/whl/cu128 --no-input
if errorlevel 1 (
    echo [WARN] CUDA PyTorch setup failed; continuing with CPU if available.
    goto :cpu_ready
)

"%PYTHON%" -c "import torch; raise SystemExit(0 if torch.cuda.is_available() else 1)" >nul 2>&1
if errorlevel 1 (
    echo [WARN] CUDA is still unavailable; continuing with CPU if available.
    goto :cpu_ready
)

:gpu_ready
"%PYTHON%" -c "import torch; print('[GPU] Using ' + torch.cuda.get_device_name(0))"
if errorlevel 1 exit /b 1
goto :start_pipeline

:cpu_ready
"%PYTHON%" -c "import torch; print('[CPU] CUDA is unavailable; using CPU.')"
if errorlevel 1 (
    echo [ERROR] PyTorch is not usable. Check the dependency installation output.
    exit /b 1
)

:start_pipeline
"%PYTHON%" -c "import torch, torchvision, timm, PIL, ultralytics" >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Pipeline 2 dependencies are not usable in the selected environment.
    exit /b 1
)

if "%INSTALL_ONLY%"=="1" exit /b 0

if "%~1"=="" (
    echo Usage: run.bat --camera-id PAKISTAN-TEST-01 --image "test_images\vehicle.jpg"
    echo        run.bat --camera-id PAKISTAN-TEST-01 --all
    echo        run.bat --worker
    exit /b 2
)

if /I "%~1"=="--worker" goto :worker

echo [RUN] Starting Pipeline 2 with arguments: %*
"%PYTHON%" main.py %*
exit /b %ERRORLEVEL%

:worker
if not defined DATABASE_URL (
    echo [ERROR] Set DATABASE_URL before starting the Pipeline 2 worker.
    exit /b 2
)
echo [RUN] Starting Pipeline 2 event worker.
"%PYTHON%" worker.py
exit /b %ERRORLEVEL%
