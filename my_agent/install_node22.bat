@echo off
echo ========================================
echo   Node.js 22 升级脚本
echo ========================================
echo.

echo 正在检查当前Node.js版本...
node --version
echo.

echo 正在下载Node.js 22...
curl -fsSL https://nodejs.org/dist/v22.13.0/node-v22.13.0-x64.msi -o node22.msi
echo.

if exist node22.msi (
    echo 下载完成，正在安装...
    msiexec /i node22.msi /quiet
    echo 安装中，请稍候...
    timeout /t 10
    echo.
    echo 安装完成！正在验证...
    call where node
    node --version
    echo.
    echo 正在安装Codex...
    npm install -g @openai/codex
    echo.
    echo 所有安装完成！
) else (
    echo 下载失败，请检查网络连接
)
echo.
pause