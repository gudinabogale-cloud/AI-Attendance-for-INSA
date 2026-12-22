# AI Attendance System — Launch Script
# =====================================
# First-time setup:
#   pip install -r backend\requirements.txt
#
# Then just run this file:
#   .\run.ps1

Write-Host ""
Write-Host "  AI Attendance System - JIT ECE" -ForegroundColor Cyan
Write-Host "  ================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "  Starting server..." -ForegroundColor Green
Write-Host "  Open: http://localhost:5000" -ForegroundColor Yellow
Write-Host ""
Write-Host "  Admin login -> username: admin  |  password: admin123" -ForegroundColor Magenta
Write-Host ""

Set-Location $PSScriptRoot
python backend\app.py
