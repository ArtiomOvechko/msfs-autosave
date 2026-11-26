param([string]$Project)
$ErrorActionPreference = 'Stop'
$fixture = Join-Path $env:TEMP ('autosave-setup-check-' + [guid]::NewGuid().ToString('N').Substring(0,8))
$env:APPDATA = Join-Path $fixture 'roaming'
$env:LOCALAPPDATA = Join-Path $fixture 'local'
foreach ($year in '2020','2024') {
    $content = Join-Path $fixture $year
    $configName = if ($year -eq '2024') { 'Microsoft Flight Simulator 2024' } else { 'Microsoft Flight Simulator' }
    $config = Join-Path $env:APPDATA $configName
    New-Item -ItemType Directory -Path (Join-Path $content 'Community'), $config -Force | Out-Null
    Set-Content -LiteralPath (Join-Path $config 'UserCfg.opt') -Value ('InstalledPackagesPath "{0}"' -f $content)
}
$fixture
$exe = Join-Path $Project 'dist\MSFSAutosaveSetup.exe'
Start-Process -FilePath $exe -Wait
foreach ($year in '2020','2024') {
    $destination = Join-Path $fixture "$year\Community\msfs-autosave"
    if (Test-Path -LiteralPath $destination) { throw "A package remains at $destination." }
}
'Setup closed with both temporary Community folders clean.'
