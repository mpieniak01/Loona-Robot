param([switch]$Audit)

$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    & git rev-parse --is-inside-work-tree | Out-Null
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    $tracked = & git ls-files
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $private = $tracked | Where-Object {
        $_ -match '(^|/)(\.venv(?:-audit)?/|\.env(?:\.|$)|loona\.local\.toml$|account\.json$|login-result\.txt$)' -or
        $_ -match '\.(pem|key|p12|pfx|crt|cer|der|pcap|pcapng|apk)$'
    }
    if ($private) { throw "Private files in Git: $($private -join ', ')" }
    & git grep --cached -I -l -E '^-----BEGIN (([A-Z0-9 ]+ )?PRIVATE KEY|CERTIFICATE)-----[[:space:]]*$' --
    if ($LASTEXITCODE -eq 0) { throw 'TLS material marker in tracked files.' }
    if ($LASTEXITCODE -ne 1) { exit $LASTEXITCODE }

    & .\start.ps1 -InstallOnly
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
    & $python -m pip check
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & $python -B -m unittest discover -s tests -q
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    $node = Get-Command node -ErrorAction SilentlyContinue
    if ($node) {
        foreach ($script in @('loona_robot/web/panel.js', 'loona_robot/web/i18n.js')) {
            & $node.Source --check $script
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        }
        $mediaScript = [regex]::Match((Get-Content loona_robot/web/media.html -Raw -Encoding UTF8), '(?s)<script>(.*?)</script>')
        if (-not $mediaScript.Success) { throw 'Missing WebRTC script.' }
        $mediaScript.Groups[1].Value | & $node.Source --check
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } else {
        Write-Output 'JavaScript syntax check skipped because Node.js is unavailable.'
    }

    if ($Audit) {
        $auditPython = Join-Path $PSScriptRoot '.venv-audit/Scripts/python.exe'
        if (-not (Test-Path -LiteralPath $auditPython)) {
            & py -3.13 -m venv .venv-audit
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        }
        & $auditPython -m pip --disable-pip-version-check install --only-binary=:all: 'pip-audit==2.10.1'
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

        $snapshot = New-TemporaryFile
        try {
            $packages = & $python -m pip freeze --exclude pip --exclude setuptools --exclude wheel
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
            Set-Content -LiteralPath $snapshot.FullName -Value $packages -Encoding utf8
            & $auditPython -m pip_audit --disable-pip --no-deps -r $snapshot.FullName
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        } finally {
            Remove-Item -LiteralPath $snapshot.FullName
        }
    }
} finally {
    Pop-Location
}
