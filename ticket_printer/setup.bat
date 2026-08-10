@echo off
REM Instalacion del impresor termico LAVAMASTER (Windows)
cd /d "%~dp0"

echo ============================================
echo  LAVAMASTER - Instalacion del impresor
echo ============================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo ERROR: Python no esta instalado.
    echo Descargalo de https://www.python.org/downloads/
    echo Marca "Add python.exe to PATH" al instalarlo.
    pause
    exit /b 1
)

if not exist .venv (
    echo Creando entorno virtual...
    python -m venv .venv
)
call .venv\Scripts\activate.bat

echo Instalando dependencias...
python -m pip install --upgrade pip
pip install -r requirements.txt
if errorlevel 1 (
    echo ERROR: no se pudieron instalar las dependencias.
    pause
    exit /b 1
)

echo.
echo Listo!
echo.
echo Ahora: copia config.ini.example a config.ini y editalo
echo        (servidor, usuario, impresora, puerto, secreto).
echo.
echo Para probar:  listener.py --scan
echo Para iniciar: listener.py
echo.
pause
