@echo off
setlocal
"%~dp0.venv\Scripts\python.exe" "%~dp0scripts\uninstall_plugin.py"
if errorlevel 1 exit /b %ERRORLEVEL%
"%~dp0.venv\Scripts\python.exe" -m pip uninstall -y delphi-compiler-mcp
exit /b %ERRORLEVEL%
