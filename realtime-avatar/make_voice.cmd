@echo off
rem Make your voice file:  make_voice.cmd your_recording.wav ["the words in the recording"]
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0make_voice.ps1" %*
