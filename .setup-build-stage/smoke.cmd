@echo off
powershell.exe -NoProfile -Command "& ([ScriptBlock]::Create((Get-Content -Raw -LiteralPath '%~dp0smoke.ps1'))) -Project (Resolve-Path '%~dp0..').Path" > "%~dp0smoke.log" 2>&1
