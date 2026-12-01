$ErrorActionPreference = "Stop"

$workspace = Split-Path -Parent $MyInvocation.MyCommand.Path
$bootstrapScript = Join-Path $workspace "run.ps1"
$nodeDirectory = Join-Path $workspace "next.js"
$pipeline1Launcher = Join-Path $workspace "pipeline_1\run.bat"
$pipeline2Launcher = Join-Path $workspace "pipeline_2\run.bat"
$databaseConfig = Join-Path $workspace "pgsql\db_config.env"
$databaseLauncher = Join-Path $workspace "pgsql\run_db.bat"
Remove-Item Env:\CPK_SKIP_SETUP -ErrorAction SilentlyContinue

function Invoke-Checked([string]$FilePath, [string[]]$Arguments, [string]$Failure) {
    & $FilePath @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Failure (exit $LASTEXITCODE)." }
}

function Read-EnvironmentValues([string]$Path) {
    $values = @{}
    foreach ($line in Get-Content -LiteralPath $Path) {
        if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$') {
            $value = $matches[2].Trim()
            if ($value.Length -ge 2 -and $value.StartsWith('"') -and $value.EndsWith('"')) {
                $value = $value.Substring(1, $value.Length - 2).Replace('\"', '"')
            } elseif ($value.Length -ge 2 -and $value.StartsWith("'") -and $value.EndsWith("'")) {
                $value = $value.Substring(1, $value.Length - 2)
            }
            $values[$matches[1]] = $value
        }
    }
    return $values
}

function Write-EnvironmentValues([string]$Path, [hashtable]$Values) {
    $lines = @("# Local workspace environment. Do not commit this file.")
    foreach ($key in ($Values.Keys | Sort-Object)) {
        $value = [string]$Values[$key]
        if ($value.Contains("`r") -or $value.Contains("`n")) {
            throw "Environment value $key contains a newline; refusing to write it."
        }
        $lines += "$key=$value"
    }
    [System.IO.File]::WriteAllLines($Path, $lines, [System.Text.UTF8Encoding]::new($false))
}

function New-LocalDatabasePassword {
    $bytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    return ([BitConverter]::ToString($bytes) -replace "-", "").ToLowerInvariant()
}

function Write-LocalDatabaseConfig([string]$HostName, [int]$Port, [string]$Name, [string]$User, [string]$Password) {
    $lines = @(
        "DB_HOST=$HostName",
        "DB_PORT=$Port",
        "DB_NAME=$Name",
        "DB_USER=$User",
        "DB_PASS=$Password"
    )
    [System.IO.File]::WriteAllLines($databaseConfig, $lines, [System.Text.UTF8Encoding]::new($false))
}

if (-not (Get-Command git.exe -ErrorAction SilentlyContinue)) {
    throw "Git for Windows is required. Install Git, then rerun install.bat."
}
if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) {
    throw "Node.js 20 or newer is required. Install Node.js, then rerun install.bat."
}
$nodeVersionText = (& node.exe --version).Trim().TrimStart("v")
$nodeVersion = [version]$nodeVersionText
if ($nodeVersion.Major -lt 20) {
    throw "Node.js 20 or newer is required; found $nodeVersionText."
}

Write-Host "[ENV] Preparing the private shared .env without printing values..."
Invoke-Checked "powershell.exe" @(
    "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass",
    "-File", $bootstrapScript, "-BootstrapOnly"
) "Shared environment preparation failed"

$envFile = Join-Path $workspace ".env"
$envValues = Read-EnvironmentValues $envFile
$databaseUrl = [string]$envValues["DATABASE_URL"]
$unpooledUrl = [string]$envValues["DATABASE_URL_UNPOOLED"]
$directUrl = [string]$envValues["DATABASE_URL_DIRECT"]
$serviceToken = [string]$envValues["SERVICE_TOKEN"]
$pipelineToken = [string]$envValues["PIPELINE_TOKEN"]

if ($unpooledUrl -and $directUrl -and $unpooledUrl -cne $directUrl) {
    throw "DATABASE_URL_UNPOOLED and DATABASE_URL_DIRECT differ in .env. Resolve the connection before installation."
}
if ($serviceToken -and $pipelineToken -and $serviceToken -cne $pipelineToken) {
    throw "SERVICE_TOKEN and PIPELINE_TOKEN differ in .env. Resolve the relay credential before installation."
}
if (-not $serviceToken) {
    $serviceToken = if ($pipelineToken) { $pipelineToken } else { New-LocalDatabasePassword }
    $envValues["SERVICE_TOKEN"] = $serviceToken
}
if (-not $pipelineToken) {
    $pipelineToken = $serviceToken
    $envValues["PIPELINE_TOKEN"] = $pipelineToken
}
if ([string]::IsNullOrWhiteSpace([string]$envValues["SESSION_SECRET"])) {
    $envValues["SESSION_SECRET"] = New-LocalDatabasePassword
}
if ([string]::IsNullOrWhiteSpace($databaseUrl)) {
    if ($directUrl) {
        $databaseUrl = $directUrl
        $envValues["DATABASE_URL"] = $databaseUrl
        Write-EnvironmentValues $envFile $envValues
    } elseif ($unpooledUrl) {
        $databaseUrl = $unpooledUrl
        $envValues["DATABASE_URL"] = $databaseUrl
        Write-EnvironmentValues $envFile $envValues
    }
}

if ([string]::IsNullOrWhiteSpace($databaseUrl) -and (Test-Path -LiteralPath $databaseConfig -PathType Leaf)) {
    $dbValues = Read-EnvironmentValues $databaseConfig
    $dbHost = if ($dbValues["DB_HOST"]) { [string]$dbValues["DB_HOST"] } else { "127.0.0.1" }
    $dbPort = if ($dbValues["DB_PORT"]) { [int]$dbValues["DB_PORT"] } else { 5433 }
    $dbName = [string]$dbValues["DB_NAME"]
    $dbUser = if ($dbValues["DB_USER"]) { [string]$dbValues["DB_USER"] } else { "postgres" }
    $dbPassword = [string]$dbValues["DB_PASS"]
    if (-not $dbName -or -not $dbPassword) {
        throw "The existing pgsql\db_config.env is incomplete; fix it before installation."
    }
    $databaseUrl = "postgresql://$([Uri]::EscapeDataString($dbUser)):$([Uri]::EscapeDataString($dbPassword))@$dbHost`:$dbPort/$([Uri]::EscapeDataString($dbName))"
    $envValues["DATABASE_URL"] = $databaseUrl
    $envValues["DATABASE_URL_UNPOOLED"] = $databaseUrl
    $envValues["DATABASE_URL_DIRECT"] = $databaseUrl
    Write-EnvironmentValues $envFile $envValues
} elseif ([string]::IsNullOrWhiteSpace($databaseUrl)) {
    $dbHost = "127.0.0.1"
    $dbPort = 5433
    $dbName = "traffic_cpk"
    $dbUser = "postgres"
    $dbPassword = New-LocalDatabasePassword
    Write-LocalDatabaseConfig $dbHost $dbPort $dbName $dbUser $dbPassword
    $databaseUrl = "postgresql://$dbUser`:$dbPassword@$dbHost`:$dbPort/$dbName"
    $envValues["DATABASE_URL"] = $databaseUrl
    $envValues["DATABASE_URL_UNPOOLED"] = $databaseUrl
    $envValues["DATABASE_URL_DIRECT"] = $databaseUrl
    Write-EnvironmentValues $envFile $envValues
}

$databaseUri = $null
if (-not [string]::IsNullOrWhiteSpace($databaseUrl)) {
    try { $databaseUri = [Uri]$databaseUrl } catch { throw "DATABASE_URL in .env is not a valid PostgreSQL URL." }
}
$isLocalDatabase = $databaseUri -and $databaseUri.Host -in @("localhost", "127.0.0.1", "::1")
if ($isLocalDatabase) {
    $userInfo = $databaseUri.UserInfo
    $separator = $userInfo.IndexOf(":")
    if ($separator -lt 0) { throw "Local DATABASE_URL must include a database user and password." }
    $dbUser = [Uri]::UnescapeDataString($userInfo.Substring(0, $separator))
    $dbPassword = [Uri]::UnescapeDataString($userInfo.Substring($separator + 1))
    $dbName = [Uri]::UnescapeDataString($databaseUri.AbsolutePath.TrimStart("/"))
    if ($dbUser -notmatch '^[a-z_][a-z0-9_]{0,62}$' -or $dbName -notmatch '^[a-z_][a-z0-9_]{0,62}$') {
        throw "Local DATABASE_URL must use lowercase PostgreSQL role and database names."
    }
    if (Test-Path -LiteralPath $databaseConfig -PathType Leaf) {
        $existingDb = Read-EnvironmentValues $databaseConfig
        $existingHost = if ($existingDb["DB_HOST"]) { [string]$existingDb["DB_HOST"] } else { "127.0.0.1" }
        $existingPort = if ($existingDb["DB_PORT"]) { [int]$existingDb["DB_PORT"] } else { 5433 }
        if ($existingHost -ine $databaseUri.Host -or $existingPort -ne $databaseUri.Port -or
            [string]$existingDb["DB_NAME"] -cne $dbName -or [string]$existingDb["DB_USER"] -cne $dbUser -or
            [string]$existingDb["DB_PASS"] -cne $dbPassword) {
            throw "Local DATABASE_URL does not match pgsql\db_config.env. Resolve the mismatch without changing the existing database."
        }
    } else {
        if ($dbPassword -notmatch '^[A-Za-z0-9._-]{1,128}$') {
            throw "Local DATABASE_URL password uses characters unsafe for the batch database launcher. Provide a private db_config.env with a compatible password."
        }
        Write-LocalDatabaseConfig $databaseUri.Host $databaseUri.Port $dbName $dbUser $dbPassword
    }
}

foreach ($key in $envValues.Keys) {
    $value = [string]$envValues[$key]
    if ($value.Length -ge 2 -and $value.StartsWith('"') -and $value.EndsWith('"')) {
        $value = $value.Substring(1, $value.Length - 2).Replace('\"', '"')
    } elseif ($value.Length -ge 2 -and $value.StartsWith("'") -and $value.EndsWith("'")) {
        $value = $value.Substring(1, $value.Length - 2)
    }
    [Environment]::SetEnvironmentVariable($key, $value, "Process")
}
Write-EnvironmentValues $envFile $envValues

$rootGit = & git.exe -C $workspace rev-parse --show-toplevel 2>$null
if ($LASTEXITCODE -eq 0 -and [System.IO.Path]::GetFullPath($rootGit.Trim()) -ieq [System.IO.Path]::GetFullPath($workspace)) {
    & git.exe -C $workspace lfs version
    if ($LASTEXITCODE -ne 0) {
        throw "Git LFS is required to fetch the Pipeline 2 model files. Install Git LFS and rerun install.bat."
    }
    Invoke-Checked "git.exe" @("-C", $workspace, "lfs", "pull") "Git LFS model download failed"
}

$requiredModels = @(
    "pipeline_2\models\best_model.pth",
    "pipeline_2\models\efficientnet_b3_stanford300_augv2_best.pt",
    "pipeline_2\models\car_damage.pt"
)
foreach ($relativePath in $requiredModels) {
    $modelPath = Join-Path $workspace $relativePath
    if (-not (Test-Path -LiteralPath $modelPath -PathType Leaf)) {
        throw "Required model file is missing: $relativePath. Restore Git LFS files and rerun install.bat."
    }
    if ((Get-Item -LiteralPath $modelPath).Length -lt 1048576) {
        throw "Required model file is incomplete: $relativePath. Run 'git lfs pull' and rerun install.bat."
    }
}

if ($isLocalDatabase) {
    Write-Host "[DB] Checking portable PostgreSQL runtime files and private configuration..."
    Invoke-Checked $databaseLauncher @("--check") "Portable PostgreSQL setup is incomplete"
}

Write-Host "[PIPELINE 1] Installing Python dependencies and selecting the available CPU/GPU runtime..."
Invoke-Checked $pipeline1Launcher @("--install-only") "Pipeline 1 setup failed"

Write-Host "[PIPELINE 2] Installing Python dependencies and selecting the available CPU/GPU runtime..."
Invoke-Checked $pipeline2Launcher @("--install-only") "Pipeline 2 setup failed"

Write-Host "[NEXT] Installing locked dependencies..."
Push-Location $nodeDirectory
try {
    Invoke-Checked "npm.cmd" @("ci", "--no-audit", "--no-fund") "Next.js dependency installation failed"
    Write-Host "[NEXT] Building the production application..."
    Invoke-Checked "npm.cmd" @("run", "build") "Next.js production build failed"
} finally {
    Pop-Location
}

$testVideo = Join-Path $workspace "videos\pakistan.mp4"
if (Test-Path -LiteralPath $testVideo -PathType Leaf) {
    if (-not (Get-Command ffmpeg.exe -ErrorAction SilentlyContinue)) {
        throw "The local Pakistan test video is present, but ffmpeg.exe is not on PATH. Install FFmpeg or remove the local test video before production startup."
    }
    $mediaServer = Join-Path $workspace "stream\mediamtx.exe"
    if (-not (Test-Path -LiteralPath $mediaServer -PathType Leaf) -or (Get-Item -LiteralPath $mediaServer).Length -lt 1048576) {
        throw "MediaMTX is missing or incomplete. Run 'git lfs pull' and rerun install.bat."
    }
}

Write-Host "[OK] Installation complete. Configure the private .env, then run run.bat."
