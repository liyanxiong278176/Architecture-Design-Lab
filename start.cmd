@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
if not exist .lab mkdir .lab
set "TEMP=%CD%\.lab"
set "TMP=%TEMP%"
docker info >nul 2>&1 || (echo Please start Docker Desktop first. & goto fail)
where python >nul 2>&1 || (echo Python 3.11+ required. & goto fail)
python -c "import json,sys,urllib.request as u;data=json.load(u.urlopen('http://127.0.0.1:18765/api/catalog',timeout=2));sys.exit(0 if data and all(t.get('steps') for t in data) else 2)" >nul 2>&1
if errorlevel 2 (echo Outdated controller on port 18765. Close it and retry. & goto fail)
if not errorlevel 1 (
    start "" http://127.0.0.1:18765/
    exit /b
)
if exist "D:\jdk21\jdk-21.0.10\bin\java.exe" set "JAVA_HOME=D:\jdk21\jdk-21.0.10"
if defined JAVA_HOME set "PATH=%JAVA_HOME%\bin;%PATH%"
if exist "D:\apache-maven-3.9.9\bin\mvn.cmd" set "PATH=D:\apache-maven-3.9.9\bin;%PATH%"
if not exist service\target\classes\lab\ShardRouter.class goto backend
if not exist service\target\lab.jar goto backend
if "%1"=="build" goto backend
goto web
:backend
call mvn.cmd -B -f service\pom.xml clean package || goto fail
:web
if not exist web\dist\index.html goto frontend
if not "%1"=="build" goto run
:frontend
pushd web
call npm.cmd ci --no-audit --no-fund || goto fail
call npm.cmd run build || goto fail
popd
:run
python -c "import psycopg" 2>nul || python -m pip install "psycopg[binary]>=3.2,<4" || goto fail
python lab.py
if errorlevel 1 goto fail
exit /b
:fail
echo Check Docker, Python, JDK 21, Maven and Node.js, then retry.
pause
exit /b 1
