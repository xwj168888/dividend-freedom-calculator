# 🕊️ 财务自由计算器 · A股 + 美股三支柱选股与持仓追踪系统 (v2.0)

基于 **Python 3.10+ / Streamlit / Plotly / SQLite** 构建的本地轻量级跨市场投资与财务自由追踪系统。
支持**「80% A股红利低波 + 10% 美股股息贵族 + 10% 美股优质成长」**三支柱选股、实时汇率折算、红利税阶梯计算、双口径财务自由进度追踪、12个月现金流日历，以及配套离线图文手册 [user_manual.html](user_manual.html)。

> **新手请直接看下面的「小白傻瓜式部署指南」**，不需要任何编程基础，Windows 和 macOS 均已做好一键启动脚本！

---

## 一、小白傻瓜式部署指南（Windows 篇）

### 第 1 步：安装 Python（如果电脑已经装过 Python 3.10+ 可跳过）
1. 打开 Python 官网下载页：<https://www.python.org/downloads/windows/>，点击下载最新的 **Python 3.11 或 3.12** 安装包。
2. 双击安装包时，**最下面有一个 `Add python.exe to PATH` 复选框，一定要打勾！** 然后点 `Install Now` 一路下一步完成。

### 第 2 步：下载并解压本项目
- 如果从 GitHub 或 Google 云盘下载了压缩包，请右键解压到一个**纯英文或常见本地目录**（例如 `D:\dividend_freedom_app`）。

### 第 3 步：配置 A股数据源 Token（可选，1分钟搞定）
1. 在项目根目录找到 `.env.example` 文件，复制一份并改名为 `.env`（如果直接双击第4步的启动脚本，程序也会自动帮你复制一份 `.env`）。
2. 右键用“记事本”打开 `.env`，把里面的 `your_tushare_token_here` 替换成你自己的 [Tushare Pro](https://tushare.pro/) Token（建议 2000 积分账户）并保存。
   - *说明：如果你暂时只看美股数据，不填 Token 也可以直接启动使用美股选股、ETF 对比与持仓追踪功能。*

### 第 4 步：双击 `run.bat` 一键启动！
1. 找到文件夹里的 **`run.bat`**，直接**双击运行**。
2. 脚本会自动完成以下事情：
   - 自动检测你的 Python 3.10+ 环境；
   - 首次运行时自动创建 `.venv` 虚拟环境，并使用国内清华镜像源自动安装 `requirements.txt` 里的所有依赖库（首次约需 1~3 分钟，黑框窗口里出现滚动文字属于正常安装）；
   - 安装完成后自动启动服务，并在你的默认浏览器弹出网页 **`http://localhost:8501`**。
3. **小贴士**：
   - 保持那个黑框窗口开着不要关，关闭黑框即退出程序；
   - 首次打开网页若命令行提示输入 Email，直接按一下键盘 **回车键 (Enter)** 即可跳过。

---

## 二、小白傻瓜式部署指南（macOS 篇 · M1/M2/M3/M4 与 Intel 通用）

### 第 1 步：安装 Python 3.10+（如已安装可跳过）
- 打开官网 <https://www.python.org/downloads/macos/> 下载通用 `.pkg` 安装包双击安装即可；
- 如果你习惯用 Homebrew，也可以在“终端 (Terminal)”里运行：`brew install python@3.12`。

### 第 2 步：下载代码并配置 `.env`
1. 将项目文件夹放到“文稿”或“桌面”等目录。
2. 复制 `.env.example` 改名为 `.env`（第 3 步启动脚本也会自动帮你生成），用系统自带“文本编辑”打开填入你的 `TUSHARE_TOKEN` 并保存。

### 第 3 步：一键启动 `start_mac.command`
1. 打开 Mac 自带的 **「终端 (Terminal)」**，输入 `cd `（注意后面有个空格），把项目文件夹直接拖进终端窗口里，按回车进入项目目录。
2. 复制下面这行命令粘贴进终端并按回车（赋予脚本执行权限并运行）：
   ```bash
   chmod +x start_mac.command && ./start_mac.command
   ```
3. 以后每次想打开软件，直接在终端跑 `./start_mac.command`，或者在访达 (Finder) 中双击 `start_mac.command` 即可自动激活环境并弹出浏览器。
   - *若 Mac 弹窗提示“无法验证开发者”：按住 `Control` 键点击 `start_mac.command` → 选择「打开」→ 再点「打开」即可放行。*

---

## 三、进阶手动命令行启动（可选）

如果你更习惯手动管理虚拟环境，可在项目根目录打开终端执行：

```bash
# 1. 创建并激活虚拟环境
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS / Linux: source .venv/bin/activate

# 2. 安装依赖（国内推荐使用清华镜像）
pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple

# 3. 准备配置文件
# 复制 .env.example 为 .env 并填入 TUSHARE_TOKEN

# 4. 启动网页
streamlit run app.py
```

---

## 四、核心功能概览（v2.0）

1. **三大选股引擎 (`🎯 长期红利与优质成长选股`)**
   - **🇨🇳 A股红利低波选股**：支持「沪深300 + 中证红利」「仅中证红利(000922.CSI)」「全A股两阶段粗筛」，适配 Tushare 2000 积分限流保护与本地断点续传缓存。
   - **🇺🇸 美股股息贵族选股**：内置约 66 只美股股息贵族与高息 ETF（全中文名称+中文板块显示），自动按近 365 天真实分红算 TTM 股息率。
   - **🚀 US 美股优质成长选股（双轨并行）**：
     - **轨道 A（护城河个股）**：内置 30 只核心成长巨头（含 `BRK-B`、`MSFT`、`NVDA`、`AAPL` 等），计算**股东总收益率（TTM股息率 + 净回购率）**，内置**金融/控股巨头特判开关**保护伯克希尔，缺失字段自动归一化打分不报错。
     - **轨道 B（核心 ETF 横向对比）**：内置 `QQQ`、`QQQM`、`VOO`、`SPY`、`SCHG`、`VGT`、`QUAL`、`SMH`、`VUG`，零淘汰全量对比费率、1/3/5 年年化收益、夏普比率、3 年最大回撤与 **3 年价格历史分位数（择时辅助）**。
2. **持仓追踪与 80/10/10 财务自由看板 (`🕊️ 持仓与财务自由`)**
   - 一键建仓自带**实时「股数 × 价格」总金额预览**，自动按 `USD/CNY` 汇率折算人民币。
   - 精准计算 **A股差别化红利税（≤30天 20%、31~365天 10%、>365天 0% 免税）** 及 `距降税(天)` 倒计时、美股 10% W-8BEN 预扣税与成本股息率 `YoC`。
   - **三支柱再平衡监控**：对比 `80% A股红利 / 10% 美股股息贵族 / 10% 美股优质成长` 实际占比，偏离超 `±3%` 时给出下笔定投补仓方向。
   - **双口径进度条**：同时展示「口径一：纯税后股息现金流」与「口径二：含成长仓 4% SWR 安全提取率」的财务自由完成度，并带 30 年 DRIP 复利推演曲线。
3. **12个月分红现金流日历 (`📅 分红现金流日历`)** & **数据字典 (`📖 指标与公式数据字典`)**
   - 预测未来 12 个月 A股 + 美股税后现金流淡旺季；内置 26 项指标 LaTeX 公式文档与实时税后股息/YoC验算器。
   - 项目根目录附带离线全景图文手册：[user_manual.html](user_manual.html)（浏览器直接双击即可查看）。

---

## 五、常见问题排查 (FAQ)

- **Q1：Windows 在黑框里输入 `cd f:\...` 报错找不到 `app.py`？**
  - 在 Windows CMD 跨盘符切换目录必须加 `/d`（即 `cd /d f:\...`），或者**直接双击 `run.bat`** 即可免输命令。
- **Q2：拉取美股数据时部分股票超时或显示 `N/A`？**
  - 国内网络访问 Yahoo Finance 偶有波动，系统已内置限流重试和缺失字段兜底（缺失显示 `N/A` 不会崩溃）。请确保代理环境畅通后再次点击「🔄 增量更新」。
- **Q3：个人持仓和规则保存在哪里？如何备份？**
  - 全部本地持久化存储在 `data/dividend_freedom.db` 单文件中；不要把 `.env` 和 `data/*.db` 上传到公开网盘或 GitHub。备份时只需复制保存 `data/dividend_freedom.db` 或在持仓页导出 CSV 即可。

---

## 六、项目结构与云端备份同步

```text
dividend_freedom_app/
├── app.py                  # Streamlit 主入口与侧边栏导航
├── config.py               # 默认选股规则、三支柱配比、股票池与中文名映射
├── run.bat                 # Windows 小白一键启动脚本
├── start_mac.command       # macOS 小白一键启动脚本
├── user_manual.html        # 离线版 v2.0 图文使用手册（12张矢量图解）
├── requirements.txt        # Python 依赖清单
├── .env.example            # 环境变量模板 (需复制为 .env 使用)
├── db/                     # SQLite WAL 无损迁移与 DAO 持久化层
├── data_providers/         # Tushare(2000积分限流) / yfinance / FX 汇率客户端
├── core/                   # 选股打分、税引擎、组合再平衡与数据字典（与UI严格解耦）
├── ui/                     # Streamlit 视图页面
├── scripts/
│   └── sync_gdrive.py      # 一键覆盖同步代码至 Google Drive「财务自由计算器」目录
└── tests/
    └── test_core_and_db.py # 核心单元测试
```

### 后续每次修改代码后，一键覆盖同步到 Google Drive：
```bash
python scripts/sync_gdrive.py
```
> 脚本会自动跳过 `.env` 和 `data/*.db*` 等隐私/本地数据文件，对其余所有代码和文档按文件名**原地覆盖更新**到 Google Drive 的「财务自由计算器」文件夹中。

### 运行单元测试：
```bash
python -m unittest discover -s tests -v
```
