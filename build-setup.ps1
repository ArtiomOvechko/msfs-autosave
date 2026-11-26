param([string]$Module = (Join-Path $PSScriptRoot 'dist\Autosave.wasm'))
$ErrorActionPreference = 'Stop'

$moduleFile = (Resolve-Path -LiteralPath $Module).Path
$platform = py -3-64 -c 'import sysconfig; print(sysconfig.get_platform())'
if ($LASTEXITCODE -ne 0 -or $platform -ne 'win-amd64') {
    throw 'Building Setup requires Windows x64 Python with Tkinter and the Python launcher.'
}

$work = Join-Path ([IO.Path]::GetTempPath()) ('msfs-autosave-setup-' + [guid]::NewGuid().ToString('N'))
$dist = Join-Path $PSScriptRoot 'dist'
$venv = Join-Path $work 'venv'
New-Item -ItemType Directory -Path $work, $dist -Force | Out-Null
try {
    py -3-64 -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw 'Creating the Setup build environment failed.' }
    $python = Join-Path $venv 'Scripts\python.exe'
    & $python -m pip install 'pyinstaller==6.16.0'
    if ($LASTEXITCODE -ne 0) { throw 'Installing PyInstaller failed.' }

    & $python (Join-Path $PSScriptRoot 'package_plugin.py') $moduleFile $work
    if ($LASTEXITCODE -ne 0) { throw 'Building the Community payload failed.' }
    $package = Join-Path $work 'msfs-autosave'
    $icon = Join-Path $PSScriptRoot 'setup.ico'
    $iconLicense = Join-Path $PSScriptRoot 'setup-icon-license.txt'
    $pyinstallerArgs = @(
        '--noconfirm', '--clean', '--onefile', '--windowed', '--name', 'MSFSAutosaveSetup',
        '--distpath', $dist, '--workpath', (Join-Path $work 'build'), '--specpath', $work,
        '--icon', $icon, '--add-data', "$icon;.", '--add-data', "$iconLicense;.",
        '--add-data', "$package;payload",
        (Join-Path $PSScriptRoot 'installer.py')
    )
    & $python -m PyInstaller @pyinstallerArgs
    if ($LASTEXITCODE -ne 0) { throw 'Building Setup failed.' }
    Write-Host "Setup ready at $(Join-Path $dist 'MSFSAutosaveSetup.exe')"
} finally {
    Remove-Item -LiteralPath $work -Recurse -Force
}
