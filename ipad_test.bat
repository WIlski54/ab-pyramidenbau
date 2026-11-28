@echo off
rem iPad-Test im Heimnetz: startet das Arbeitsblatt mit https (noetig fuer das Mikrofon bei "Ipi live").
rem Der PC und das iPad muessen im selben WLAN/Netz sein. Beenden: dieses Fenster schliessen.
cd /d "%~dp0"
python -c "import cryptography" 2>nul || python -m pip install -q cryptography
python -c "import flask_socketio, dotenv" 2>nul || python -m pip install -q -r requirements.txt
set AB_HTTPS=1
set ASYNC_MODE=threading
if "%PORT%"=="" set PORT=5443
if "%LEHRER_PASSWORD%"=="" set LEHRER_PASSWORD=test
echo.
echo  Lehrer-Passwort fuer den Test: %LEHRER_PASSWORD%
python app.py
pause
