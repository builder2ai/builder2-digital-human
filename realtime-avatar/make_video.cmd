@echo off
rem Record an explainer from your material:  make_video.cmd course "topic" [-Pro] [-Script my_script.txt]
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0make_video.ps1" %*
