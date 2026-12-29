@echo off
REM ==========================================================
REM  Oeffnet den Ordner mit den ASTRA-Logdateien und die Datei
REM  von heute (astra-JJJJ-MM-TT.log) im Editor. Doppelklick genuegt.
REM ==========================================================
set "LOGS=%~dp0data\logs"
if not exist "%LOGS%" mkdir "%LOGS%"
start "" explorer "%LOGS%"
for /f %%d in ('powershell -NoProfile -Command "Get-Date -Format yyyy-MM-dd"') do set "HEUTE=%%d"
if exist "%LOGS%\astra-%HEUTE%.log" start "" notepad "%LOGS%\astra-%HEUTE%.log"
