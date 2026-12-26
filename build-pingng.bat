@echo off
setlocal
cd /d "%~dp0"
rem Xray AAR provenance is checked by app:verifyPinnedXrayAar during Gradle preBuild.
rem Do not pin the previous AAR checksum here: a verified v26.12.22 AAR has a new hash.

echo Building PingNG...
call gradlew.bat assemblePlaystoreDebug
if errorlevel 1 exit /b 1

python tools\verify_root_tun_apk.py app\build\outputs\apk\playstore\debug
if errorlevel 1 exit /b 1

echo.
echo APK output folder:
echo %CD%\app\build\outputs\apk\playstore\debug
endlocal
