$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
New-Item -ItemType Directory -Force build | Out-Null
go build -o build/ressync-core.exe ./cmd/ressync-core
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$previousGoos = $env:GOOS
$previousGoarch = $env:GOARCH
$env:GOOS = 'linux'
$env:GOARCH = 'amd64'
try {
    go build -o build/ressync-bridge-linux-amd64 ./cmd/ressync-bridge
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    if ($null -eq $previousGoos) { Remove-Item Env:GOOS -ErrorAction SilentlyContinue } else { $env:GOOS = $previousGoos }
    if ($null -eq $previousGoarch) { Remove-Item Env:GOARCH -ErrorAction SilentlyContinue } else { $env:GOARCH = $previousGoarch }
}
