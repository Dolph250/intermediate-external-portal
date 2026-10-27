@echo off
REM Double-click to start the public data portal on this PC (http://localhost:5180/rsa-data-portal/).
REM It reads the latest catalogue metadata first (token in web\.env.metadata.local).
cd /d "%~dp0web"
if not exist node_modules (
  echo Installing packages, first time only...
  call npm install
)
call npm run dev
pause
