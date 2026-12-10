$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
& (Join-Path $PSScriptRoot 'build.ps1')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$stage = Join-Path (Resolve-Path build).Path ('package-' + [Guid]::NewGuid().ToString('N'))
$app = Join-Path $stage 'app'
$ui = Join-Path $stage 'ui-update'
New-Item -ItemType Directory -Force (Join-Path $app 'ui'), (Join-Path $app 'bin'), (Join-Path $ui 'ui') | Out-Null
Get-ChildItem ui -Filter '*.py' -File | Copy-Item -Destination (Join-Path $app 'ui')
Get-ChildItem ui -Filter '*.py' -File | Copy-Item -Destination (Join-Path $ui 'ui')
Copy-Item ui/assets -Destination (Join-Path $app 'ui') -Recurse
Copy-Item ui/assets -Destination (Join-Path $ui 'ui') -Recurse
Copy-Item requirements.txt, CLIENT-DEPENDENCIES.md, start-client.cmd -Destination $app
Copy-Item requirements.txt, CLIENT-DEPENDENCIES.md, start-client.cmd -Destination $ui
Copy-Item versions.yaml -Destination $app
$managed = @('requirements.txt', 'CLIENT-DEPENDENCIES.md', 'start-client.cmd') + @(Get-ChildItem ui -Filter '*.py' -File | ForEach-Object { 'ui/' + $_.Name })
$managed += @(Get-ChildItem ui/assets -File | ForEach-Object { 'ui/assets/' + $_.Name })
[System.IO.File]::WriteAllText((Join-Path $app 'managed-ui.json'), (ConvertTo-Json -InputObject $managed), [System.Text.UTF8Encoding]::new($false))
Copy-Item build/ressync-core.exe -Destination (Join-Path $app 'bin')
Compress-Archive -Path (Join-Path $app '*') -DestinationPath build/client-windows-x64.zip -Force
Compress-Archive -Path (Join-Path $ui '*') -DestinationPath build/ui-update.zip -Force
Copy-Item versions.yaml -Destination build/package-versions.yaml -Force
python scripts/publish_update.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host 'Artifacts: build/client-windows-x64.zip, build/ui-update.zip, build/ressync-core.exe, build/ressync-bridge-linux-amd64'
