Write-Host "======================================================================" -ForegroundColor Cyan
Write-Host "   Starting Campus Resolution & Student Council Local Web App" -ForegroundColor Green
Write-Host "   Local URL: http://127.0.0.1:5000" -ForegroundColor Yellow
Write-Host "======================================================================" -ForegroundColor Cyan
Write-Host ""
Start-Process "http://127.0.0.1:5000"
python app.py
