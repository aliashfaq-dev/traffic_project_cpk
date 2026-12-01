param([switch]$BootstrapOnly)

$ErrorActionPreference = "Stop"

$workspace = Split-Path -Parent $MyInvocation.MyCommand.Path
$envFile = Join-Path $workspace ".env"
$envExample = Join-Path $workspace ".env.example"
$pipeline1Env = Join-Path $workspace "pipeline_1\.env"
$nextEnv = Join-Path $workspace "next.js\.env.local"

function Read-EnvFile([string]$path) {
    $values = @{}
    if (-not (Test-Path -LiteralPath $path)) { return $values }
    foreach ($line in Get-Content -LiteralPath $path) {
        if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$') {
            $key = $matches[1]
            $value = $matches[2].Trim()
            if ($value.Length -ge 2 -and $value.StartsWith('"') -and $value.EndsWith('"')) {
                $value = $value.Substring(1, $value.Length - 2).Replace('\"', '"')
            } elseif ($value.Length -ge 2 -and $value.StartsWith("'") -and $value.EndsWith("'")) {
                $value = $value.Substring(1, $value.Length - 2)
            }
            $values[$key] = $value
        }
    }
    return $values
}

function Save-EnvFile([string]$path, [hashtable]$values) {
    $lines = @(
        "# Local workspace environment. Do not commit this file.",
        "# Generated from .env.example and existing private app env files."
    )
    foreach ($key in ($values.Keys | Sort-Object)) {
        $value = [string]$values[$key]
        if ($value.Contains("`r") -or $value.Contains("`n")) {
            throw "Environment value $key contains a newline; refusing to write an ambiguous .env file."
        }
        $lines += "$key=$value"
    }
    [System.IO.File]::WriteAllLines($path, $lines, [System.Text.UTF8Encoding]::new($false))
}

function New-Secret {
    $bytes = New-Object byte[] 48
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    return ([BitConverter]::ToString($bytes) -replace "-", "").ToLowerInvariant()
}

if (-not (Test-Path -LiteralPath $envFile)) {
    $values = Read-EnvFile $envExample
    foreach ($sourcePath in @($pipeline1Env, $nextEnv)) {
        $source = Read-EnvFile $sourcePath
        foreach ($key in $source.Keys) {
            $incoming = [string]$source[$key]
            if ([string]::IsNullOrWhiteSpace($incoming)) { continue }
            if ($values.ContainsKey($key) -and -not [string]::IsNullOrWhiteSpace([string]$values[$key]) -and [string]$values[$key] -cne $incoming) {
                throw "Conflicting values for $key in existing app env files. Resolve them before creating the shared .env."
            }
            $values[$key] = $incoming
        }
    }
    if ($values["SERVICE_TOKEN"] -and $values["PIPELINE_TOKEN"] -and $values["SERVICE_TOKEN"] -cne $values["PIPELINE_TOKEN"]) {
        throw "SERVICE_TOKEN and PIPELINE_TOKEN differ in the existing env files. Resolve the relay credential before creating the shared .env."
    }
    if (-not $values["SERVICE_TOKEN"] -and $values["PIPELINE_TOKEN"]) {
        $values["SERVICE_TOKEN"] = $values["PIPELINE_TOKEN"]
    }
    if ([string]::IsNullOrWhiteSpace([string]$values["SERVICE_TOKEN"])) {
        $values["SERVICE_TOKEN"] = New-Secret
    }
    $values["PIPELINE_TOKEN"] = $values["SERVICE_TOKEN"]
    if ($values["DATABASE_URL_UNPOOLED"] -and $values["DATABASE_URL_DIRECT"] -and $values["DATABASE_URL_UNPOOLED"] -cne $values["DATABASE_URL_DIRECT"]) {
        throw "DATABASE_URL_UNPOOLED and DATABASE_URL_DIRECT differ. Resolve the direct database endpoint before creating the shared .env."
    }
    if (-not $values["DATABASE_URL_UNPOOLED"] -and $values["DATABASE_URL_DIRECT"]) {
        $values["DATABASE_URL_UNPOOLED"] = $values["DATABASE_URL_DIRECT"]
    }
    if (-not $values["DATABASE_URL_DIRECT"] -and $values["DATABASE_URL_UNPOOLED"]) {
        $values["DATABASE_URL_DIRECT"] = $values["DATABASE_URL_UNPOOLED"]
    }
    if ([string]::IsNullOrWhiteSpace([string]$values["SESSION_SECRET"])) {
        $values["SESSION_SECRET"] = New-Secret
    }
    Save-EnvFile $envFile $values
    Write-Host "[ENV] Created shared parent .env. Existing matching application values were carried forward."
}

$shared = Read-EnvFile $envFile
foreach ($key in $shared.Keys) {
    [Environment]::SetEnvironmentVariable($key, [string]$shared[$key], "Process")
}

if ($BootstrapOnly) {
    Write-Host "[ENV] Shared environment is ready; values are not printed."
    exit 0
}

if ($env:SERVICE_TOKEN -and $env:PIPELINE_TOKEN -and $env:SERVICE_TOKEN -cne $env:PIPELINE_TOKEN) {
    throw "SERVICE_TOKEN and PIPELINE_TOKEN differ in the parent .env."
}
if (-not $env:DATABASE_URL) {
    throw "DATABASE_URL is missing in the parent .env. Configure it before launch."
}
if (-not $env:SERVICE_TOKEN) {
    throw "SERVICE_TOKEN is missing in the parent .env."
}
if (-not $env:PIPELINE_TOKEN) { $env:PIPELINE_TOKEN = $env:SERVICE_TOKEN }
if ($env:DATABASE_URL_UNPOOLED -and $env:DATABASE_URL_DIRECT -and $env:DATABASE_URL_UNPOOLED -cne $env:DATABASE_URL_DIRECT) {
    throw "DATABASE_URL_UNPOOLED and DATABASE_URL_DIRECT differ in the parent .env."
}
if (-not $env:DATABASE_URL_UNPOOLED -and $env:DATABASE_URL_DIRECT) { $env:DATABASE_URL_UNPOOLED = $env:DATABASE_URL_DIRECT }
if (-not $env:DATABASE_URL_DIRECT -and $env:DATABASE_URL_UNPOOLED) { $env:DATABASE_URL_DIRECT = $env:DATABASE_URL_UNPOOLED }
if (-not $env:PIPELINE_URL) { $env:PIPELINE_URL = $env:SERVICE_URL }
if (-not $env:SERVICE_WS_URL) { $env:SERVICE_WS_URL = "ws://127.0.0.1:8000" }

$env:VIDEO_DIR = Join-Path $workspace "videos"
$null = New-Item -ItemType Directory -Force -Path $env:VIDEO_DIR
$env:PIPELINE_SNAPSHOT_ROOT = Join-Path $workspace "output\snapshots"
$env:CACHE_DIR = Join-Path $workspace "next.js\.cache\images"
$env:PYTHONPATH = Join-Path $workspace "pipeline_1"

$postgresLauncher = Join-Path $workspace "pgsql\run_db.bat"
$pipeline1Launcher = Join-Path $workspace "pipeline_1\run.bat"
$pipeline2Launcher = Join-Path $workspace "pipeline_2\run.bat"
$nextDirectory = Join-Path $workspace "next.js"

if (-not (Test-Path -LiteralPath $pipeline1Launcher)) { throw "Pipeline 1 launcher is missing." }
if (-not (Test-Path -LiteralPath $pipeline2Launcher)) { throw "Pipeline 2 launcher is missing." }
if (-not (Test-Path -LiteralPath (Join-Path $nextDirectory "package.json"))) { throw "Next.js package.json is missing." }
if (-not (Test-Path -LiteralPath (Join-Path $nextDirectory ".next\BUILD_ID"))) {
    throw "The Next.js production build is missing. Run install.bat before run.bat."
}

$databaseUri = $null
try { $databaseUri = [Uri]$env:DATABASE_URL } catch { throw "DATABASE_URL is not a valid PostgreSQL URL." }
$isLocalDatabase = $databaseUri.Host -in @("localhost", "127.0.0.1", "::1")
if ($isLocalDatabase) {
    if (-not (Test-Path -LiteralPath $postgresLauncher)) { throw "Portable PostgreSQL launcher is missing." }
    Write-Host "[DB] Starting portable PostgreSQL..."
    & $postgresLauncher
    if ($LASTEXITCODE -ne 0) { throw "Portable PostgreSQL failed to start (exit $LASTEXITCODE)." }
} else {
    Write-Host "[DB] Using the configured external PostgreSQL endpoint."
}

$streamDirectory = Join-Path $workspace "stream"
$streamLauncher = Join-Path $streamDirectory "start.bat"
$testVideo = Join-Path $workspace "videos\pakistan.mp4"
if (Test-Path -LiteralPath $testVideo -PathType Leaf) {
    if (-not (Test-Path -LiteralPath $streamLauncher)) { throw "Local RTSP stream launcher is missing." }
    $existingPublisher = Get-CimInstance Win32_Process -Filter "Name = 'ffmpeg.exe'" |
        Where-Object { $_.CommandLine -and $_.CommandLine.Contains(":8554/pakistan") }
    if ($existingPublisher) {
        Write-Host "[STREAM] Pakistan RTSP publisher is already running; not starting a duplicate."
    } else {
        if (-not (Get-Command ffmpeg.exe -ErrorAction SilentlyContinue)) {
            throw "ffmpeg.exe is required for the local Pakistan test video and must be available on PATH."
        }
        Write-Host "[STREAM] Opening the local Pakistan RTSP publisher in its own window..."
        $streamProcess = Start-Process -FilePath $env:ComSpec -ArgumentList @("/k", "start.bat") -WorkingDirectory $streamDirectory -PassThru -WindowStyle Normal
        Start-Sleep -Seconds 2
        if ($streamProcess.HasExited) { throw "Local RTSP publisher exited during startup." }
    }
} else {
    Write-Host "[STREAM] No local videos\pakistan.mp4 found; skipping the optional test stream."
}

Write-Host "[PIPELINE 1] Starting database supervisor, API, and WebSocket relay..."
$env:CPK_SKIP_SETUP = "1"
$p1 = Start-Process -FilePath $env:ComSpec -ArgumentList @("/c", "run.bat") -WorkingDirectory (Join-Path $workspace "pipeline_1") -PassThru -WindowStyle Normal
$healthUrl = "http://127.0.0.1:8000/health"
$healthy = $false
for ($attempt = 0; $attempt -lt 90; $attempt++) {
    if ($p1.HasExited) { throw "Pipeline 1 exited before its API/WebSocket relay became healthy." }
    try {
        $health = Invoke-RestMethod -Uri $healthUrl -TimeoutSec 2
        if ($health.service_version) { $healthy = $true; break }
    } catch { Start-Sleep -Seconds 1 }
}
if (-not $healthy) { throw "Pipeline 1 API/WebSocket relay did not become healthy at $healthUrl." }

Write-Host "[NEXT] Applying frontend database schema..."
Push-Location $nextDirectory
try {
    & npm.cmd run db:migrate
    if ($LASTEXITCODE -ne 0) { throw "Frontend database migration failed (exit $LASTEXITCODE)." }
} finally { Pop-Location }

Write-Host "[PIPELINE 2] Starting the staged analysis worker..."
$p2 = Start-Process -FilePath $env:ComSpec -ArgumentList @("/c", "run.bat --worker") -WorkingDirectory (Join-Path $workspace "pipeline_2") -PassThru -WindowStyle Normal
Start-Sleep -Seconds 2
if ($p2.HasExited) { throw "Pipeline 2 worker exited during startup; check its minimized console." }

Write-Host "[NEXT] Starting the production server at http://localhost:3000 ..."
Start-Process -FilePath $env:ComSpec -ArgumentList @("/k", "npm.cmd start") -WorkingDirectory $nextDirectory -WindowStyle Normal

Write-Host "[OK] Startup sequence complete. Keep the service consoles open; close each one to stop its service."
