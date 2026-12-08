@echo off
rem Start one scenario:  start.cmd product   (no name: pick from a list)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
