param([string]$Module = (Join-Path $PSScriptRoot 'dist\Autosave.wasm'))
$ErrorActionPreference = 'Stop'

$moduleFile = (Resolve-Path -LiteralPath $Module).ProviderPath
$platform = py -3-64 -c 'import sysconfig; print(sysconfig.get_platform())'
if ($LASTEXITCODE -ne 0 -or $platform -ne 'win-amd64') {
    throw 'Building Setup requires Windows x64 Python with Tkinter and the Python launcher.'
}
$pythonRoot = py -3-64 -c 'import sys; print(sys.base_prefix)'

$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
$visualStudio = if (Test-Path -LiteralPath $vswhere) { & $vswhere -latest -products '*' -property installationPath }
$vcvars = if ($visualStudio) { Join-Path $visualStudio 'VC\Auxiliary\Build\vcvars64.bat' }
$vcArguments = ''
if (!$vcvars -or !(Test-Path -LiteralPath $vcvars)) {
    $vcvars = if ($visualStudio) { Join-Path $visualStudio 'Common7\Tools\VsDevCmd.bat' }
    $vcArguments = '-arch=x64 -host_arch=x64 -vcvars_ver=14.0'
}
if (!$vcvars -or !(Test-Path -LiteralPath $vcvars)) {
    throw 'Building Setup requires Visual C++ x64 build tools and the Windows SDK.'
}

$work = Join-Path ([IO.Path]::GetTempPath()) ('msfs-autosave-setup-' + [guid]::NewGuid().ToString('N'))
$dist = Join-Path $PSScriptRoot 'dist'
$bundle = Join-Path $work 'MSFSAutosaveSetup'
New-Item -ItemType Directory -Path $work, $dist -Force | Out-Null
try {
    py -3-64 -B (Join-Path $PSScriptRoot 'package_setup.py') $moduleFile $bundle
    if ($LASTEXITCODE -ne 0) { throw 'Collecting the Setup runtime and payload failed.' }

    $resource = Join-Path $work 'setup.res'
    $object = Join-Path $work 'setup.obj'
    $executable = Join-Path $bundle 'MSFSAutosaveSetup.exe'
    $compile = Join-Path $work 'compile.cmd'
    @"
@echo off
call "$vcvars" $vcArguments
if errorlevel 1 exit /b 1
rc /nologo /I "$PSScriptRoot" /fo "$resource" "$PSScriptRoot\setup-launcher.rc"
if errorlevel 1 exit /b 1
cl /nologo /O2 /MT /EHsc /DUNICODE /D_UNICODE /I"$pythonRoot\include" /Fo"$object" /Fe"$executable" "$PSScriptRoot\setup-launcher.cpp" "$resource" /link /LIBPATH:"$pythonRoot\libs" /SUBSYSTEM:WINDOWS /MANIFEST:NO /DYNAMICBASE /NXCOMPAT user32.lib
exit /b %errorlevel%
"@ | Set-Content -LiteralPath $compile -Encoding ascii
    Push-Location -LiteralPath $work
    try {
        & cmd.exe /d /c $compile
    } finally {
        Pop-Location
    }
    if ($LASTEXITCODE -ne 0) { throw 'Compiling the Setup launcher failed.' }

    $archive = Join-Path $work 'MSFSAutosaveSetup.zip'
    Compress-Archive -LiteralPath $bundle -DestinationPath $archive
    $destination = Join-Path $dist 'MSFSAutosaveSetup'
    $expected = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot 'dist\MSFSAutosaveSetup'))
    if ([IO.Path]::GetFullPath($destination) -ne $expected) {
        throw 'Unexpected Setup output path.'
    }
    if (Test-Path -LiteralPath $destination) {
        Remove-Item -LiteralPath $destination -Recurse -Force
    }
    Copy-Item -LiteralPath $bundle -Destination $dist -Recurse
    Copy-Item -LiteralPath $archive -Destination $dist -Force
    $legacy = Join-Path $dist 'MSFSAutosaveSetup.exe'
    if (Test-Path -LiteralPath $legacy -PathType Leaf) {
        Remove-Item -LiteralPath $legacy
    }
    Write-Host "Setup ready at $(Join-Path $dist 'MSFSAutosaveSetup.zip'). Extract the complete folder and run MSFSAutosaveSetup.exe inside it."
} finally {
    if ([IO.Path]::GetFullPath($work).StartsWith([IO.Path]::GetFullPath([IO.Path]::GetTempPath()))) {
        Remove-Item -LiteralPath $work -Recurse -Force
    }
}
