@echo off
cd /d "%~dp0"
where npm.cmd >nul 2>nul
if errorlevel 1 (echo Install Node.js LTS from https://nodejs.org & pause & exit /b 1)
if not exist node_modules\vite\bin\vite.js goto install
if not exist node_modules\@fontsource\ibm-plex-sans-arabic\400.css goto install
goto run
:install
call npm.cmd install
if errorlevel 1 (echo Installation failed. Check your connection and try again. & pause & exit /b 1)
:run
call npm.cmd run dev
pause
