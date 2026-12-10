@echo off
set "HARNESS_PROJECT_DIR=C:\Users\43957\WorkBuddy\2026-11-05-09-56-25\deepseek-harness"
set "PYTHONPATH=%HARNESS_PROJECT_DIR%"
set "HARNESS_ENV_FILE=%HARNESS_PROJECT_DIR%\.env"
"C:\Users\43957\.workbuddy\binaries\python\envs\default\Scripts\python.exe" -m harness.dsh %*
