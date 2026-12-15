@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul
cd /d "%~dp0"

echo ==================================================
echo   A股+美股 三支柱选股与财务自由系统 - Windows 一键启动
echo ==================================================
echo.

REM 1. 检查并初始化 .env 配置文件
if not exist ".env" (
    if exist ".env.example" (
        copy ".env.example" ".env" >nul
        echo [提示] 已自动为你生成 .env 配置文件。
        echo        如需使用 A股 Tushare 数据，请用记事本打开 .env 填入你的 TUSHARE_TOKEN。
        echo.
    )
)

REM 2. 自动探测可用的 Python 3.10+ 解释器
set "PY_CMD="
set "PREFERRED_PY=F:\developer_tools\python\python312\python.exe"

if exist "%PREFERRED_PY%" (
    "%PREFERRED_PY%" -c "import sys; assert sys.version_info >= (3,10)" >nul 2>&1
    if !errorlevel! equ 0 set "PY_CMD=%PREFERRED_PY%"
)

if not defined PY_CMD (
    py -3 -c "import sys; assert sys.version_info >= (3,10)" >nul 2>&1
    if !errorlevel! equ 0 set "PY_CMD=py -3"
)

if not defined PY_CMD (
    python -c "import sys; assert sys.version_info >= (3,10)" >nul 2>&1
    if !errorlevel! equ 0 set "PY_CMD=python"
)

if not defined PY_CMD (
    echo [错误] 未检测到 Python 3.10 及以上版本！
    echo 请前往 https://www.python.org/downloads/ 下载安装 Python 3.10~3.12，
    echo 安装时务必勾选底部的 "Add python.exe to PATH"。
    echo.
    pause
    exit /b 1
)

echo [1/3] 已检测到 Python 环境: %PY_CMD%

REM 3. 如果当前 Python 已装好 streamlit 则直接用；否则自动建 .venv 并安装依赖
%PY_CMD% -c "import streamlit" >nul 2>&1
if %errorlevel% equ 0 (
    set "RUN_PY=%PY_CMD%"
    echo [2/3] 检测到依赖库已就绪，跳过安装。
    goto :LAUNCH
)

if not exist ".venv\Scripts\python.exe" (
    echo [2/3] 首次运行，正在创建独立虚拟环境 (.venv)...
    %PY_CMD% -m venv .venv
    if !errorlevel! neq 0 (
        echo [错误] 创建虚拟环境失败，请检查 Python 安装是否完整。
        pause
        exit /b 1
    )
)

set "RUN_PY=.venv\Scripts\python.exe"
%RUN_PY% -c "import streamlit" >nul 2>&1
if %errorlevel% neq 0 (
    echo [2/3] 正在安装所需依赖库（首次约需 1~3 分钟，请耐心等待）...
    %RUN_PY% -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
    if !errorlevel! neq 0 (
        echo [提示] 清华源安装失败，尝试默认 PyPI 官方源...
        %RUN_PY% -m pip install -r requirements.txt
        if !errorlevel! neq 0 (
            echo [错误] 依赖安装失败，请检查网络连接后重试。
            pause
            exit /b 1
        )
    )
)

:LAUNCH
echo [3/3] 正在启动本地网页（浏览器将自动打开 http://localhost:8501）...
echo       若首次弹出 Email 提示，直接按回车键即可跳过。
echo       关闭此黑框窗口即可停止程序。
echo.
%RUN_PY% -m streamlit run app.py --browser.gatherUsageStats false
pause
