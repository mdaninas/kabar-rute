@echo off
title Kabar Rute
cd /d "%~dp0"
echo Menyiapkan Kabar Rute. Yang pertama kali agak lama karena Docker mengunduh dulu.
echo.
rem web selalu dibuat ulang supaya bukti.csv dan .env dibaca lagi
docker compose up --build --detach --wait --force-recreate web
if errorlevel 1 goto gagal
start "" http://localhost:8010
exit /b 0

:gagal
echo.
docker compose logs --tail 20 web
echo.
echo Kabar Rute gagal dijalankan. Pastikan Docker Desktop sudah terbuka, lalu coba lagi.
echo Kalau masih gagal, penyebabnya biasanya tertulis di atas.
pause
exit /b 1
