@echo off
title Anna GARRF AI - Local CPU/GPU Companion
cd /d "%~dp0.."
echo ==========================================================
echo   Anna GARRF AI - Local CPU/GPU Engine Companion
echo   Listening on: http://127.0.0.1:8000
echo   Keep this window open when using Local Engine from Render
echo ==========================================================
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
pause
