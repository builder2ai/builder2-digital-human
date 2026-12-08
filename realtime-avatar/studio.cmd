@echo off
rem Builder2 studio: open the web page for talking-head videos
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0studio.ps1" %*
