param(
    [string]$SdkRoot = 'C:\MSFS SDK',
    [switch]$ModuleOnly
)
$ErrorActionPreference = 'Stop'

$source = Join-Path $PSScriptRoot 'plugin'
$wasm = Join-Path $SdkRoot 'WASM'
$sysroot = Join-Path $wasm 'wasi-sysroot'
$library = Join-Path $sysroot 'lib\wasm32-wasi'
$clang = Join-Path $wasm 'llvm\bin\clang-cl.exe'
$linker = Join-Path $wasm 'llvm\bin\wasm-ld.exe'
foreach ($tool in $clang, $linker) {
    if (!(Test-Path -LiteralPath $tool -PathType Leaf)) {
        throw "Install the MSFS 2020 SDK Core and pass its root with -SdkRoot. Missing $tool"
    }
}
$buildRoot = Join-Path ([IO.Path]::GetTempPath()) ('msfs-autosave-' + [guid]::NewGuid().ToString('N'))
$dist = Join-Path $PSScriptRoot 'dist'
New-Item -ItemType Directory -Path $buildRoot, $dist -Force | Out-Null
try {
    Copy-Item -LiteralPath $source -Destination $buildRoot -Recurse
    $project = Join-Path $buildRoot 'plugin'
    $modules = Join-Path $project 'PackageSources\modules'
    New-Item -ItemType Directory -Path $modules -Force | Out-Null
    $object = Join-Path $buildRoot 'Autosave.obj'
    $module = Join-Path $modules 'Autosave.wasm'
    $compileArgs = @(
        '--target=wasm32-unknown-wasi', '/c', '/GS-', '/clang:-O2', '/clang:-std=c++17',
        "/clang:--sysroot=$sysroot", '/clang:-fms-extensions', '/clang:-fvisibility=hidden',
        '/clang:-Wno-ignored-attributes',
        "/I$(Join-Path $wasm 'include')", "/I$(Join-Path $SdkRoot 'SimConnect SDK\include')",
        "/Fo$object", (Join-Path $project 'Autosave.cpp')
    )
    & $clang @compileArgs
    if ($LASTEXITCODE -ne 0) { throw "Autosave WASM compilation failed ($LASTEXITCODE)." }

    $linkArgs = @(
        '--no-entry', '--stack-guard-page', '--allow-undefined', '--export-dynamic', '--export-table',
        '--export=module_init', '--export=module_deinit', '--export=__wasm_call_ctors',
        '--export=malloc', '--export=free', '--export=mallinfo', '--export=mchunkit_begin',
        '--export=mchunkit_next', '--export=get_pages_state', '--export=mark_decommit_pages',
        '-o', $module, $object, '-L', $library, '-lc++', '-lc++abi', '-lc',
        (Join-Path $library 'libclang_rt.builtins-wasm32.a')
    )
    & $linker @linkArgs
    if ($LASTEXITCODE -ne 0) { throw "Autosave WASM link failed ($LASTEXITCODE)." }

    $builtModule = Join-Path $dist 'Autosave.wasm'
    Copy-Item -LiteralPath $module -Destination $builtModule -Force
    if (!$ModuleOnly) {
        & (Join-Path $PSScriptRoot 'build-setup.ps1') -Module $builtModule
    }
} finally {
    Remove-Item -LiteralPath $buildRoot -Recurse -Force
}
