param(
    [string]$Config = (Join-Path $PSScriptRoot 'loona.local.toml'),
    [ValidateRange(1, 65535)]
    [int]$Port = 8771,
    [switch]$NoBrowser,
    [switch]$Setup,
    [switch]$InstallOnly,
    [ValidateSet('pl', 'en')]
    [string]$Language = 'pl'
)

$ErrorActionPreference = 'Stop'
$Config = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Config)
Push-Location -LiteralPath $PSScriptRoot
try {
    $python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        & py -3.13 -m venv .venv
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }

    $requirements = Join-Path $PSScriptRoot 'requirements.txt'
    $stamp = Join-Path $PSScriptRoot '.venv/loona-requirements.sha256'
    $digest = (Get-FileHash -LiteralPath $requirements).Hash
    if (-not (Test-Path -LiteralPath $stamp) -or
        (Get-Content -LiteralPath $stamp -Raw).Trim() -ne $digest) {
        & $python -m pip --disable-pip-version-check install --only-binary=:all: -r $requirements
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        Set-Content -LiteralPath $stamp -Value $digest
    }

    if ($InstallOnly) {
        Write-Output 'Loona dependencies installed in .venv.'
        exit 0
    }

    $options = @('--config', $Config, '--port', $Port)
    if ($Setup) { $options = @('setup', '--lang', $Language) + $options }
    else { $options = @('serve') + $options }
    if (-not $NoBrowser) { $options += '--open-browser' }
    & $python -B -m loona_api @options
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
