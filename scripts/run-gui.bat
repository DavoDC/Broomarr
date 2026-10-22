@echo off
:: Broomarr GUI, windowless. Serves http://127.0.0.1:8472/ (port from config\config.json), loopback only by default.
:: The server runs under pythonw and this window closes at once. It is started by `gui.launch --launch` (detached, logs to
:: data\logs\), NOT by `start`, because a start child inherits this shell's pipes and a caller waiting on them would hang.
:: A preflight (python, nicegui, config, port) runs first; only when it FAILS does this window stay open with the reason,
:: because a failed windowless start would otherwise be silent. Re-running replaces a GUI already on the port.
:: Usage: run-gui.bat [--demo [--demo-scenario NAME] [--port N]] [--no-browser] [--no-watch] [--no-pause]
::        run-gui.bat --stop [--demo --port N]   stops it (console, shows the result; --stop must come first)
::        --demo serves invented fixture data on a free port (printed), no config needed.
::        --no-pause makes a failed start exit with code 2 instead of holding the window (automation).
:: Code edits restart it and the open page reloads itself (hot reload); --no-watch turns that off.
cd /d "%~dp0.."
rem launch breadcrumb: one line per launch, written before Python starts. A failed write never stops the launch.
if not exist "data\logs" mkdir "data\logs" 2>nul
set "BC_TIME=%TIME: =0%"
if exist "data\logs\" >> "data\logs\launch-breadcrumb.log" echo %DATE:~-4%-%DATE:~7,2%-%DATE:~4,2% %BC_TIME:~0,8% launch args=%*
if "%1"=="--stop" goto console
where python >nul 2>nul || goto nopython
where pythonw >nul 2>nul || goto nopython
python -m gui.launch --preflight %* || goto failed
python -m gui.launch --launch %* || goto failed
exit /b 0

:nopython
echo.
echo [FAILED] python or pythonw is not on PATH. Install Python 3 and tick "Add to PATH", then run this again.
goto hold

:failed
echo.
echo [FAILED] The GUI was not started. Fix the problem above, then run this again.

:hold
if "%1"=="--no-pause" exit /b 2
cmd /k
exit /b 2

:console
set START_TIME=%TIME%
python -m gui.launch %*
set GUI_RC=%ERRORLEVEL%
echo.
echo [DONE] Start: %START_TIME%  End: %TIME%  Exit: %GUI_RC%
exit /b %GUI_RC%
