@echo off
:: Broomarr GUI, windowless. Serves http://127.0.0.1:8472/ (port from config\config.json), loopback only by default.
:: The server runs under pythonw and this window closes at once. It is started by `gui.launch --launch` (detached, logs to
:: data\logs\) with no inherited handles, so a caller waiting on this shell's pipes does not hang.
:: `gui.launch --launch` runs the preflight (python, nicegui, config, port) itself; pythonw has no console, so a failure is
:: a message box plus a line in data\logs\launch-failures.log, and this window never stays open. Re-running replaces a GUI on the port.
:: Usage: run-gui.bat [--demo [--demo-scenario NAME] [--port N]] [--no-browser] [--no-watch] [--no-pause]
::        run-gui.bat --stop [--demo --port N]   stops it (console, shows the result; --stop must come first)
::        --demo serves invented fixture data on a free port (printed), no config needed.
::        --no-dialog skips the failure message box (automation). --no-pause is accepted and ignored.
:: Code edits restart it and the open page reloads itself (hot reload); --no-watch turns that off.
cd /d "%~dp0.."
rem launch breadcrumb: one line per launch, written before Python starts. A failed write never stops the launch.
if not exist "data\logs" mkdir "data\logs" 2>nul
set "BC_TIME=%TIME: =0%"
if exist "data\logs\" >> "data\logs\launch-breadcrumb.log" echo %DATE:~-4%-%DATE:~7,2%-%DATE:~4,2% %BC_TIME:~0,8% launch args=%*
if "%1"=="--stop" goto console
where python >nul 2>nul || goto nopython
where pythonw >nul 2>nul || goto nopython
start "" /wait pythonw -m gui.launch --launch %*
exit /b %ERRORLEVEL%

:nopython
>> "data\logs\launch-breadcrumb.log" echo %DATE% %TIME% FAILED python or pythonw not on PATH
mshta "vbscript:Execute("MsgBox ""python or pythonw is not on PATH. Install Python 3 and tick Add to PATH, then run this again."",16,""Broomarr GUI did not start"":close")"
exit /b 2

:console
set START_TIME=%TIME%
python -m gui.launch %*
set GUI_RC=%ERRORLEVEL%
echo.
echo [DONE] Start: %START_TIME%  End: %TIME%  Exit: %GUI_RC%
exit /b %GUI_RC%
