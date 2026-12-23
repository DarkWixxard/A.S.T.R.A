@echo off
REM ==========================================================
REM  Oeffnet den Ordner mit den ASTRA-Logdateien (astra.log)
REM  Doppelklick genuegt.
REM ==========================================================
if not exist "%~dp0data\logs" mkdir "%~dp0data\logs"
start "" explorer "%~dp0data\logs"
