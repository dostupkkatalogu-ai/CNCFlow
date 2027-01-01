@echo off
setlocal
cd /d "%~dp0"
set "PYVER=3.12"
set "ENV_DIR=.venv"
set "OUT=dist"
set "WORK=build"
if "%~1"=="stability" (
    set "PYVER=3.15"
    set "ENV_DIR=.venv315"
    set "OUT=dist\Stability-315"
    set "WORK=build\Stability-315"
)
if "%~1"=="frame" (
    set "PYVER=3.15"
    set "ENV_DIR=.venv315"
    set "OUT=dist\Frameless-315"
    set "WORK=build\Frameless"
)
if "%~1"=="glass" (
    set "PYVER=3.15"
    set "ENV_DIR=.venv315"
    set "OUT=dist\GlassSettings-315"
    set "WORK=build\GlassSettings"
)
if "%~1"=="recovery" (
    set "PYVER=3.15"
    set "ENV_DIR=.venv315"
    set "OUT=dist\Recovery-315"
    set "WORK=build\Recovery"
)
if "%~1"=="315" (
    set "PYVER=3.15"
    set "ENV_DIR=.venv315"
    set "OUT=dist\LiquidGlass-315"
    set "WORK=build\315"
)
if "%~1"=="312" (
    set "OUT=dist\LiquidGlass-312"
    set "WORK=build\312"
)
py -%PYVER% -m venv %ENV_DIR% || goto fail
call %ENV_DIR%\Scripts\activate.bat || goto fail
python -m pip install -r requirements.txt -c requirements-windows.txt || goto fail
python app_version.py || goto fail
python -m PyInstaller --distpath "%OUT%" --workpath "%WORK%" --noconfirm --clean --onefile --windowed --name CNCFlow --icon "app.ico" --version-file "version_info.txt" --add-data "app.ico;." --add-data "liquid.png;." --add-data "template.docx;." --add-data "chevron_dark.svg;." --add-data "chevron_light.svg;." app.py || goto fail
echo EXE: %OUT%\CNCFlow.exe
pause
exit /b 0
:fail
echo Build failed.
pause
exit /b 1
