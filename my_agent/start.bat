@echo off
chcp 65001 >nul
echo ==============================================
echo          DeepCoding AI 助手启动脚本
echo ==============================================

cd /d "%~dp0"

:: 检查虚拟环境是否存在
if not exist "venv\" (
    echo 首次运行，正在创建虚拟环境...
    python -m venv venv
    if errorlevel 1 (
        echo 错误：创建虚拟环境失败
        pause
        exit /b 1
    )
)

:: 激活虚拟环境
call venv\Scripts\activate
if errorlevel 1 (
    echo 错误：激活虚拟环境失败
    pause
    exit /b 1
)

:: 安装或更新依赖
echo 正在检查依赖...
pip install --upgrade flask flask-cors requests beautifulsoup4 lxml Pillow pytesseract PyPDF2 python-docx openpyxl python-pptx chardet duckduckgo-search tavily-python flask-limiter gunicorn pytest
if errorlevel 1 (
    echo 警告：部分依赖安装失败，尝试继续启动
)

:: 设置环境变量
set DEEPSEEK_API_KEY=sk-f78578036542435aa14acc4b2729f669

:: 启动应用
echo.
echo 启动服务中...
echo 访问地址: http://localhost:5000
echo.
python web_app.py

pause