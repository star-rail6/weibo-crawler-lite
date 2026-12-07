@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if errorlevel 1 goto use_python

py -3 -c "import flask, requests, parsel" >nul 2>nul
if errorlevel 1 goto use_python

py -3 app.py %*
goto done

:use_python
python -c "import flask, requests, parsel" >nul 2>nul
if errorlevel 1 goto missing

python app.py %*
goto done

:missing
echo.
echo Missing dependencies. Please run:
echo     py -3 -m pip install -r requirements.txt
echo.
pause

:done
if errorlevel 1 pause
