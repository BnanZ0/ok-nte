# 从源码运行

## 环境准备

- Python 3.12。
- 推荐安装 [uv](https://docs.astral.sh/uv/)。
- Windows 开发环境。

```bash
git clone https://github.com/BnanZ0/ok-nte.git
cd ok-nte
uv sync
```

## 启动

```bash
# 正式入口
python main.py

# 调试入口，输出更详细的日志
python main_debug.py
```

## 测试与静态检查

仓库使用 `unittest`。有本地虚拟环境时，优先使用它的解释器：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "*.py" --top-level-directory .
.\.venv\Scripts\python.exe -m py_compile src\flow.py
```

如已安装 Ruff，可运行：

```powershell
ruff check .
```

## 构建文档站点

文档依赖与应用依赖分离。安装后可生成可由任意静态网站服务器托管的 HTML：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-docs.txt
.\.venv\Scripts\python.exe -m mkdocs build --strict
```

默认输出目录为 `site/`。本地预览可运行：

```powershell
.\.venv\Scripts\python.exe -m mkdocs serve
```

## 后台运行 (实验性)

在「设置 → 后台运行 (实验性)」中选择以下功能。两项默认关闭。

- **后台输入 (不占用鼠标)** 使用窗口消息, 不主动移动、锁定或复位系统鼠标。需要真实光标位置或相对移动的操作可能失效。游戏本身仍可能移动鼠标。
- **伪最小化** 在一次性任务期间隐藏后台游戏窗口并让鼠标穿透。请使用窗口模式和 WGC, 让游戏保持还原状态, 并切换到其他窗口。游戏和助手需要相同权限。暂停、结束任务或关闭此开关可恢复窗口。

两项同时开启时, 助手会临时移动隐藏窗口以对齐点击位置。持续移动鼠标可能使操作延迟或失败。请先在非战斗任务中试用。
若进程异常退出后窗口仍透明, 请以相同权限运行 `python pseudo_minimize.py --restore`。
从命令行启动时, 环境变量 `OK_NTE_BACKGROUND_INPUT=1` 会强制开启后台输入, 清除变量后重启即可恢复设置控制。
