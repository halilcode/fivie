@echo off
rem fivie: cift tikla, tarayicida http://localhost:8000 acilir.
rem Kapatmak icin bu pencereyi kapat ya da Ctrl+C'ye bas.
rem Bu dosyada Turkce harf kullanma: cmd yanlis okuyor.
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo .venv klasoru bulunamadi. Bu dosya fivie proje klasorunde olmali.
  pause
  exit /b 1
)

echo fivie baslatiliyor... Kapatmak icin bu pencereyi kapat.
start "" /b cmd /c "timeout /t 3 /nobreak >nul & start http://localhost:8000"
".venv\Scripts\python.exe" manage.py runserver 127.0.0.1:8000
pause