#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

echo "=================================================="
echo "  A股+美股 三支柱选股与财务自由系统 - macOS 一键启动"
echo "=================================================="
echo ""

# 1. 自动生成 .env
if [ ! -f ".env" ] && [ -f ".env.example" ]; then
    cp ".env.example" ".env"
    echo "[提示] 已自动为你生成 .env 配置文件。"
    echo "       如需使用 A股 Tushare 数据，请用文本编辑打开 .env 填入你的 TUSHARE_TOKEN。"
    echo ""
fi

# 2. 检查 Python 3.10+
PY_BIN=""
for candidate in python3 /opt/homebrew/bin/python3 /usr/local/bin/python3; do
    if command -v "$candidate" >/dev/null 2>&1; then
        if "$candidate" -c "import sys; assert sys.version_info >= (3, 10)" >/dev/null 2>&1; then
            PY_BIN="$candidate"
            break
        fi
    fi
done

if [ -z "$PY_BIN" ]; then
    echo "[错误] 未检测到 Python 3.10 及以上版本！"
    echo "请通过以下任一方式安装 Python 3.11/3.12 后重试："
    echo "  方式1（推荐）：在浏览器打开 https://www.python.org/downloads/macos/ 下载安装包"
    echo "  方式2（Homebrew）：在终端运行 brew install python@3.12"
    echo ""
    read -n 1 -s -r -p "按任意键退出..."
    exit 1
fi

echo "[1/3] 已检测到 Python 环境: $PY_BIN ($($PY_BIN --version))"

# 3. 检查/创建虚拟环境并安装依赖
if [ ! -d ".venv" ]; then
    echo "[2/3] 首次运行，正在创建独立虚拟环境 (.venv)..."
    "$PY_BIN" -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate

if ! python -c "import streamlit" >/dev/null 2>&1; then
    echo "[2/3] 正在安装所需依赖库（首次约需 1~3 分钟，请耐心等待）..."
    python -m pip install --upgrade pip >/dev/null 2>&1 || true
    if ! python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple; then
        echo "[提示] 清华源安装失败，尝试默认 PyPI 官方源..."
        python -m pip install -r requirements.txt
    fi
else
    echo "[2/3] 检测到依赖库已就绪，跳过安装。"
fi

# 4. 启动应用
echo "[3/3] 正在启动本地网页（浏览器将自动打开 http://localhost:8501）..."
echo "      关闭此终端窗口即可停止程序。"
echo ""
python -m streamlit run app.py --browser.gatherUsageStats false
