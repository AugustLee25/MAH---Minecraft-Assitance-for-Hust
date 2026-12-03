@REM File: paper-server/start.bat
@echo off
REM Khoi dong PaperMC tu chinh thu muc nay (double-click hoac goi tu noi khac deu duoc)
chcp 65001 > nul
cd /d "%~dp0"
set JAR=paper-26.1.2-64.jar

REM Paper 26.1.2 can Java 25 tro len
where java > nul 2>&1
if errorlevel 1 (
    echo [LOI] Chua cai Java. Can Java 25 tro len, vi du Eclipse Temurin 25: https://adoptium.net/
    pause
    exit /b 1
)

REM Ban tai tu GitHub chua co server.properties (ban that chua mat khau RCON nen khong dua len):
REM tao tu ban mau. World flat co san trong thu muc world nen khong bi tao lai.
if not exist server.properties (
    copy /y server.properties.example server.properties > nul
    echo Da tao server.properties tu server.properties.example
)

REM Lan chay dau: nguoi chay server phai tu dong y Minecraft EULA
findstr /i /c:"eula=true" eula.txt > nul 2>&1
if errorlevel 1 (
    echo Minecraft EULA: https://aka.ms/MinecraftEULA
    choice /c YN /m "Ban co dong y Minecraft EULA khong"
    if errorlevel 2 (
        echo Khong dong y EULA thi khong chay duoc server.
        pause
        exit /b 1
    )
    > eula.txt echo eula=true
)

java -Xms1G -Xmx2G -Dstdout.encoding=UTF-8 -Dstderr.encoding=UTF-8 -jar %JAR% --nogui
pause
