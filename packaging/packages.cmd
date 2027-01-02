@echo off
rem Python and Jarvis's packages, fetched with uv into this folder and nowhere else.
rem The installer runs it, and "packages.cmd graphics" adds the libraries for an NVIDIA card.
setlocal
cd /d "%~dp0"
set "UV_PYTHON_INSTALL_DIR=%~dp0python"
set "UV_PYTHON_PREFERENCE=only-managed"
set "UV_PYTHON_BIN_DIR=%~dp0bin"
set "UV_CACHE_DIR=%~dp0cache"
set "UV_PROJECT_ENVIRONMENT="
set "VIRTUAL_ENV="
set "EXTRAS=--extra voice --extra piper"
if /i "%~1"=="graphics" set "EXTRAS=%EXTRAS% --extra gpu"
if exist ".venv\Lib\site-packages\nvidia\cublas" set "EXTRAS=%EXTRAS% --extra gpu"
for /L %%i in (1,1,3) do (
  bin\uv.exe sync --locked --no-dev --no-progress --python 3.12 %EXTRAS% && goto there
  ping -n 6 127.0.0.1 >nul
)
exit /b 1
:there
rem Microsoft's C++ runtime. A new PC may not have it, and the speech models need it (ADR-181).
for /d %%p in (python\cpython-3.12*) do copy /y crt\*.dll "%%p\" >nul 2>nul
rmdir /s /q cache 2>nul
exit /b 0
