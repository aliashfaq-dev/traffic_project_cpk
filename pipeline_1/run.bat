@echo off
setlocal
cd /d "%~dp0"

set "INSTALL_ONLY=0"
if /I "%~1"=="--install-only" set "INSTALL_ONLY=1"

if "%CPK_SKIP_SETUP%"=="1" if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Pipeline 1 is not installed. Run install.bat from the project root first.
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    where py >nul 2>nul
    if not errorlevel 1 (
        py -3.14 -m venv .venv
        if errorlevel 1 (
            py -3.12 -m venv .venv
            if errorlevel 1 (
                python -c "import sys; raise SystemExit(sys.version_info[:2] not in {(3,12),(3,14)})" >nul 2>nul
                if errorlevel 1 (
                    echo [ERROR] Python 3.12 or 3.14 is required. Install one and rerun this script.
                    exit /b 1
                )
                python -m venv .venv
            )
        )
    ) else (
        python -c "import sys; raise SystemExit(sys.version_info[:2] not in {(3,12),(3,14)})" >nul 2>nul
        if errorlevel 1 (
            echo [ERROR] Python 3.12 or 3.14 is required. Install one and rerun this script.
            exit /b 1
        )
        python -m venv .venv
    )
    if errorlevel 1 (
        echo [ERROR] Could not create the virtual environment.
        exit /b 1
    )
)

set "PYTHON=%CD%\.venv\Scripts\python.exe"
if not "%CPK_SKIP_SETUP%"=="1" (
    "%PYTHON%" -m pip install --disable-pip-version-check -r requirements.txt -r requirements-worker.txt
    if errorlevel 1 exit /b 1
)

set "HAS_NVIDIA=0"
where nvidia-smi >nul 2>nul
if not errorlevel 1 (
    nvidia-smi -L >nul 2>nul
    if not errorlevel 1 set "HAS_NVIDIA=1"
)
if "%HAS_NVIDIA%"=="0" (
    "%PYTHON%" -c "import torch; raise SystemExit(0 if torch.cuda.is_available() else 1)" >nul 2>nul
    if not errorlevel 1 set "HAS_NVIDIA=1"
)

if "%HAS_NVIDIA%"=="1" (
    echo [GPU] NVIDIA CUDA device detected. Preparing GPU runtimes if needed...
    "%PYTHON%" -c "import torch, onnxruntime as ort; raise SystemExit(0 if torch.version.cuda and 'CUDAExecutionProvider' in ort.get_available_providers() else 1)" >nul 2>nul
    if errorlevel 1 (
        if "%CPK_SKIP_SETUP%"=="1" (
            echo [ERROR] CUDA runtimes are missing. Run install.bat from the project root.
            exit /b 1
        )
        "%PYTHON%" -m pip uninstall -y onnxruntime onnxruntime-gpu
        "%PYTHON%" -m pip install --upgrade --force-reinstall torch torchvision --index-url https://download.pytorch.org/whl/cu128
        if errorlevel 1 (
            echo [ERROR] Could not install CUDA-enabled PyTorch.
            exit /b 1
        )
        "%PYTHON%" -m pip install "onnxruntime-gpu[cuda,cudnn]"
        if errorlevel 1 (
            echo [ERROR] Could not install CUDA-enabled ONNX Runtime.
            exit /b 1
        )
    )
    "%PYTHON%" tools\check_gpu.py
    if errorlevel 1 (
        echo [ERROR] NVIDIA hardware was detected, but CUDA verification failed. Fix the driver/runtime before starting.
        exit /b 1
    )
) else (
    echo [CPU] No usable NVIDIA CUDA device detected; using CPU mode.
    if "%CPK_SKIP_SETUP%"=="1" (
        "%PYTHON%" -c "import torch, onnxruntime"
        if errorlevel 1 (
            echo [ERROR] CPU runtimes are missing. Run install.bat from the project root.
            exit /b 1
        )
    ) else (
        "%PYTHON%" -c "import torch; raise SystemExit(0 if torch.version.cuda is None else 1)" >nul 2>nul
        if errorlevel 1 (
            "%PYTHON%" -m pip install --upgrade --force-reinstall torch torchvision --index-url https://download.pytorch.org/whl/cpu
            if errorlevel 1 exit /b 1
        )
        "%PYTHON%" -c "import onnxruntime"
        if errorlevel 1 (
            "%PYTHON%" -m pip install onnxruntime
            if errorlevel 1 exit /b 1
        )
    )
)

if "%INSTALL_ONLY%"=="1" exit /b 0

if not exist ".env" echo [INFO] .env is absent; configure DATABASE_URL and SERVICE_TOKEN in the process environment.
"%PYTHON%" main.py --check
if errorlevel 1 exit /b 1

set "SERVICE_HEALTH_URL=http://127.0.0.1:8000/health"
call :service_healthy
if errorlevel 1 (
    echo [SERVICE] Starting the local API and WebSocket relay...
    start "Pipeline 1 API and WebSocket" cmd /k ""%PYTHON%" -m service.app"
    call :wait_for_service
    if errorlevel 1 exit /b 1
) else (
    echo [SERVICE] API and WebSocket relay are already healthy.
)

powershell -NoProfile -Command "$python = '%PYTHON%'; $process = Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -ieq $python -and $_.CommandLine -match 'main\.py' }; if ($process) { exit 10 }"
if errorlevel 10 (
    echo [SUPERVISOR] Pipeline 1 is already running; not starting a duplicate.
    exit /b 0
)
if errorlevel 1 (
    echo [ERROR] Could not check whether the Pipeline 1 supervisor is already running.
    exit /b 1
)

"%PYTHON%" main.py %*
exit /b %errorlevel%

:wait_for_service
for /L %%I in (1,1,30) do (
    call :service_healthy
    if not errorlevel 1 (
        echo [SERVICE] API and WebSocket relay are healthy.
        exit /b 0
    )
    timeout /t 1 /nobreak >nul
)
echo [ERROR] API/WebSocket relay did not become healthy at %SERVICE_HEALTH_URL%.
echo [ERROR] Camera workers will not be started.
exit /b 1

:service_healthy
curl.exe --silent --fail --max-time 2 "%SERVICE_HEALTH_URL%" | "%PYTHON%" -c "import json,sys; d=json.load(sys.stdin); sys.exit(0 if isinstance(d,dict) and all(k in d for k in ('service_version','python_version','gpu_available','torch_cuda','ort_providers')) else 1)" >nul 2>nul
exit /b %errorlevel%
