@echo off
chcp 65001 >nul
title 网易云音乐实时歌词推送服务

echo ===================================================
echo 正在检查 Python 环境与依赖...
echo ===================================================

python -m pip install -r requirements.txt --quiet

echo 正在启动网易云音乐实时歌词服务...
python main.py

pause
