@echo off
title RTSP Stream - Pakistan.mp4

set "VIDEO_FILE=%~dp0..\videos\pakistan.mp4"
if not exist "%VIDEO_FILE%" (
    echo [ERROR] Test video is missing: "%VIDEO_FILE%"
    echo Place the Pakistan test clip in the project videos folder.
    pause
    exit /b 1
)

where ffmpeg.exe >nul 2>nul
if errorlevel 1 (
    echo [ERROR] ffmpeg.exe was not found on PATH.
    echo Install FFmpeg or add ffmpeg.exe to PATH, then run this script again.
    pause
    exit /b 1
)

for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /i "IPv4"') do (
    for /f "tokens=1" %%b in ("%%a") do set IP=%%b
)

if not defined IP (
    echo [ERROR] No IPv4 address was found for the RTSP publisher.
    pause
    exit /b 1
)

powershell.exe -NoProfile -Command "$client = New-Object System.Net.Sockets.TcpClient; try { $client.Connect('127.0.0.1',8554); exit 0 } catch { exit 1 } finally { $client.Dispose() }" >nul 2>&1
if errorlevel 1 (
    echo Starting MediaMTX Server in its own window...
    start "MediaMTX RTSP Server" cmd /k mediamtx.exe
    timeout /t 2 /nobreak >nul
) else (
    echo Reusing the MediaMTX server already listening on port 8554.
)

cls
echo ========================================================
echo   RTSP publisher URL:
echo.
echo   rtsp://%IP%:8554/pakistan
echo ========================================================
echo.
echo FFmpeg will publish the looping Pakistan video below.

ffmpeg -loglevel error -re -stream_loop -1 -i "%VIDEO_FILE%" -c:v copy -an -f rtsp -rtsp_transport tcp rtsp://%IP%:8554/pakistan
if errorlevel 1 echo [ERROR] FFmpeg stopped; check the URL, port 8554, and stream file.
pause
