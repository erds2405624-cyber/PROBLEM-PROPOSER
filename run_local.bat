@echo off
title Campus Resolution Portal - Local Server
echo ======================================================================
echo    Starting Campus Resolution & Student Council Local Web App
echo    URL: http://127.0.0.1:5000
echo ======================================================================
echo.
echo Opening your web browser to http://127.0.0.1:5000 ...
start "" http://127.0.0.1:5000
echo.
python app.py
pause
