@echo off
rem Nuitka-Onefile-Build (Windows) mit Icon. Erzeugt dist\paperfinder.exe
rem Auf einem Windows-Rechner ausfuehren; Cross-Compile von Linux geht
rem mit Nuitka in der Regel nicht. Doppelklick = Autostart-Poll + UI.
setlocal
cd /d %~dp0
if not exist .venv\Scripts\python.exe (
  py -m venv .venv
  .venv\Scripts\pip install -q nuitka ordered-set zstandard pillow
)
.venv\Scripts\python assets\make_icon.py
.venv\Scripts\python -m nuitka ^
  --onefile ^
  --output-dir=dist ^
  --output-filename=paperfinder.exe ^
  --windows-icon-from-ico=assets\icon.ico ^
  --company-name="paperFinder" ^
  --product-name="paperFinder" ^
  --file-version=1.1.0 ^
  paperfinder_app.py
echo Fertig: dist\paperfinder.exe
dist\paperfinder.exe --help >nul && echo Smoke: --help OK
endlocal
