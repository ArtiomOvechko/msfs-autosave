@echo off
powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; $project=(Resolve-Path '%~dp0..').Path; $env:Path=(Join-Path $env:LOCALAPPDATA 'Programs\Python\Launcher')+';'+$env:Path; $code=(Get-Content -Raw (Join-Path $project 'build-setup.ps1')).Replace('$PSScriptRoot', '$project'); & ([ScriptBlock]::Create($code))" > "%~dp0build.log" 2>&1
if errorlevel 1 (echo Setup build failed. See build.log.) else (echo Setup build completed.)
