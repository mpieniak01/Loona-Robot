param(
    [string]$Config = (Join-Path $PSScriptRoot 'loona.local.toml'),
    [ValidateRange(1, 65535)]
    [int]$Port = 8771,
    [switch]$NoBrowser,
    [switch]$InstallOnly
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

    $options = @('serve', '--config', $Config, '--port', $Port)
    if (-not $NoBrowser) { $options += '--open-browser' }
    & $python -B -m loona_api @options
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
