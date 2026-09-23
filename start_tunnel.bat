@echo off
title Campus Resolution Portal - Public Device Access Tunnel
echo ======================================================================
echo    Starting Public HTTPS Tunnel for Mobile and Remote Devices
echo    Local Server Target: http://127.0.0.1:5000
echo ======================================================================
echo.
echo Connecting to tunnel... Your public HTTPS link will appear below:
echo.
ssh -o StrictHostKeyChecking=no -R 80:127.0.0.1:5000 nokey@localhost.run
pause
