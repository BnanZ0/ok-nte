# PyInstaller 打包

此目录维护 OK-NTE 的 Windows `onedir` 构建配置。项目路径由 spec 和脚本所在位置推导。

## 构建

在项目根目录执行以下命令, 使用项目 `.venv` 中的 Python 3.12 和应用依赖:

```powershell
uv sync
uv pip install --python .venv\Scripts\python.exe -r packaging\requirements.txt
.\packaging\build.ps1
```

已有完整 `.venv` 时可跳过 `uv sync`。构建脚本不会自动安装依赖。
`uv sync` 可能移除单独安装的构建工具, 后续构建前需要重新执行第二条命令。

输出为 `dist/ok-nte/ok-nte.exe`, 中间文件位于 `build/pyinstaller/`。
构建会替换旧的 `dist/ok-nte/`, 请先退出其中运行的程序, 将 `user_data/`、`configs/` 和日志保存到其他位置。
构建脚本会在调用 PyInstaller 前, 自动清除旧输出目录 `cache/openvino/*.blob` 的只读属性, 避免 OpenVINO 运行缓存阻止清理。程序仍需先退出, 以释放可能占用的文件。
分发时压缩整个 `dist/ok-nte/` 目录, 不能只复制 EXE。
`build/` 和 `dist/` 已由项目 `.gitignore` 排除。

## 输出目录

```text
dist/ok-nte/
  ok-nte.exe
  _internal/        # Python、第三方库、DLL 和冻结应用模块
  assets/           # 模型、图片、声音和内置曲目 (midi/)
  icons/
  i18n/
  README.md
  SPONSOR.md
  LICENSE
```

`build.ps1` 在 PyInstaller 构建完成后, 将应用资源和说明文件按原目录结构复制到 EXE 旁。单独运行 spec 不会执行此复制步骤; 分发完整包请使用构建脚本。
个人 MIDI、收藏、送礼资料和自定义角色存放在 EXE 旁的 `user_data/`。备份个人资料和设置时, 请同时复制 `user_data/` 和 `configs/`。冻结程序启动时将工作目录设为 EXE 所在目录, 避免快捷方式的工作目录影响数据位置。
应用继续使用原有资源路径和 `get_path_relative_to_exe`, 不需要为 `_internal` 改写资源读取或覆盖 ok-script 的路径函数。第三方库自己的运行资源仍随对应库放在 `_internal`。

## 配置说明

- `ok-nte.spec`: 全量收集应用 `src` 的动态导入, 内置角色及 `BaseChar`、`Support` 以 `.py` 源码放在 `_internal/src/char/`, 不进入 PYZ, 供源码加载和读取使用; 具体内置角色支持发现、查看和复制。`src/tasks/` 全部任务模块及子目录也以源码放在 `_internal/src/tasks/`, 从源码加载执行。`src/char/core/`、`src/char/custom/`、`src/char/workshop/` 和其余应用模块只收集到 PYZ。修改角色或任务源码后需重启程序才能重新加载。使用 PyInstaller 原生 `_internal` 布局收集依赖; 应用模型、图标、翻译和公开 MIDI 由构建脚本放到 EXE 旁。
- 启动入口统一使用项目根目录的 `main.py`。它在加载应用之前调用 `multiprocessing.freeze_support()`, 让 MIDI 进程池工作进程进入正确入口; 普通源码运行时该调用没有作用。
- EXE 图标使用 `icons/icon.png`, 构建时由 PyInstaller 通过 Pillow 转换为 Windows 图标格式。应用窗口图标仍由应用配置加载同一 PNG。
- EXE 使用无控制台窗口模式 (`console=False`), 对应源码通过 `pythonw.exe main.py` 启动的效果。冻结 EXE 使用 PyInstaller 窗口版启动器, 不依赖外部 `pythonw.exe`; 构建脚本使用 `python.exe` 显示构建日志。
- EXE 内嵌请求管理员权限的 manifest (`uac_admin=True`), 正常启动时由 Windows 发起权限提升请求。该构建选项适用于冻结 EXE, 源码直接运行的权限由启动方式决定。
- 第三方 Python 模块由 PyInstaller 分析导入关系, 并自动使用已安装的 hook。spec 不再遍历第三方库的全部 `.py`。
- spec 显式补齐 `win32timezone` 隐藏导入。pywin32 在转换 COM 日期时从 C 扩展动态加载该模块, Windows 计划任务的时间读取依赖它。
- `hooks/hook-ok.py`: 通过官方隔离查询接口读取当前 ok-script 的延迟导入表, 补齐相应模块, 收集 UI 资源和包元数据。该 hook 依赖当前版本的 `_LAZY_IMPORTS` 结构, 升级 ok-script 后需复核。
- `hooks/hook-onnxocr.py`: 补齐 OCR 模型和字典。
- `hooks/hook-openvino.py`: 补齐原生运行时动态加载的设备插件、模型前端 DLL 和配套 JSON; Python 模块依赖由正常分析处理。
- Qt 使用 PyInstaller 内置的 PySide6 hook, 不再手动删除 ICU DLL。
- 构建脚本以 Python `-I` 隔离模式运行, 忽略外部 Python 路径和用户包; 构建进程的 PATH 仅保留 `.venv/Scripts` 与 Windows 系统目录, 并清除外部 Qt/QML 搜索路径。脚本退出后恢复调用进程的环境变量, 不修改系统环境设置。
- 内置识别资源来自 `assets/`。`ok_templates/` 是模板编辑器保存截图的本地目录, 不随正式包收集; 模板编辑器需要时会创建该目录。
- 应用依赖来自当前 `.venv`; 构建工具版本记录在 `requirements.txt`。依赖或资源变化会改变包体积和文件数。
- OpenVINO hook 仅收集运行 DLL 和配套数据, 不全量收集开发头文件和静态导入库。

该目录只定义冻结包构建。原有 setup/pip 更新流程保持原有入口。
Mirror 的包发布、启动器适配和运行时更新需另外接入; 仅添加此配置不会自动切换发布方式。
构建完成后仍需验证实际桌面显示、游戏窗口交互和声音设备。

参考: [PyInstaller 官方 hook 机制](https://pyinstaller.org/en/stable/hooks.html)、[隐藏导入说明](https://pyinstaller.org/en/stable/when-things-go-wrong.html#listing-hidden-imports)。自定义 hook 是本项目针对依赖库补齐运行资源的配置, 并非这些库的上游官方 hook。

## PyAppify Action

正式发布使用上游 PyAppify Action, 根据项目根目录的 [`pyappify.yml`](../pyappify.yml)
构建普通安装器、在线安装器、HTTP 安装器和便携 ZIP。普通安装器和在线安装器使用 Git 更新,
HTTP 安装器和便携 ZIP 使用 `package_update` 更新。本目录的 `build.ps1` 仅用于本地 PyInstaller 构建。

## 同一 Release 分两阶段更新 PyAppify

1. 在 Actions 运行 **PyAppify Launcher Prerelease**, 输入计划发布的应用 tag
   `release_tag`, 例如 `v1.3.6`。此时先不要创建正式 tag。
2. workflow 编译并签名工作流指定版本的启动器, 上传到临时 tag `pyappify-v1.3.6` 的 prerelease。
3. 根据 release 说明手动填写 `src/config.py` 的 `update_pyappify`,
   以及 `.github/workflows/build.yml` 的 `USE_RELEASE`。
4. 提交配置, 再按正常流程创建并推送正式 tag `v1.3.6`。
5. **Windows Release** 自动将原 prerelease 关联到正式 tag, 复用启动器,
   并行构建 China ZIP、China 安装器和 Global 产物。China ZIP 和更新索引上传后立即触发 Mirror酱, 无需等待安装器。
   China 任务保留内嵌双线路启动器的在线安装包。关闭 `SYNC_GITHUB_REPO` 时跳过 Global 任务。
   全部任务成功后, 汇总其余产物并正式发布, 不覆盖已上传的 China ZIP 和索引。

配置填写说明:

- `update_pyappify.to_version` 和 `sha256` 复制预构建结果; 哈希对应签名后的 EXE。
- `update_pyappify.zip_url` 使用正式 tag 的下载地址, 例如
  `https://github.com/BnanZ0/ok-nte/releases/download/v1.3.6/ok-nte-win32.zip`。
- `USE_RELEASE` 使用同一正式 tag 的 API 地址, 例如
  `https://api.github.com/repos/BnanZ0/ok-nte/releases/tags/v1.3.6`。

正式 tag 的地址在 workflow 完成关联后才可用。配置需在创建正式 tag 前提交,
这样用户更新到该版本时就能收到新的启动器更新配置。

若启动器嵌入的 `pyappify.yml` 或 `icons/` 改变, 需重新预构建。
构建失败可重跑原 workflow run。客户端仍引用的启动器 ZIP 应保持可下载。

## 结束 frozen 1.2.10 迁移支持后回归上游

**仍需支持 1.2.10 用户跳版本迁移时, 请保留以下兼容逻辑。** 旧启动器只接受单 China、单 Mirror酱 源的完整 ZIP。
恢复原生双源 ZIP 后, 仍停留在 frozen 的用户需要备份 `data/apps/ok-nte/working/` 下的个人文件并重新安装。
仅保留历史 Release 无法让旧启动器自动选择过渡版本。

### 同一个版本内清理

1. 修改 [制包 Action](../.github/actions/package/action.yml) 的 `Prepare package configuration`。
   提前上传的 ChinaZIP 任务仍只构建 China, 但删除对 `china["update"]["sources"]` 的过滤和为迁移添加的
   `china["extra_files"] = ["pyappify.yml"]`。删除对应的 1.2.10 注释和描述。
   [pyappify.yml](../pyappify.yml) 已配置 China 使用 Mirror酱 和 GitHub、Global 使用 GitHub, 无需重新添加源。
2. 从 [startup_patches.py](../src/patches/startup_patches.py) 删除 `install_package_update_patch` 的导入和调用。
   删除 `src/patches/package_update_patch.py` 和 `tests/test_package_update_patch.py`。
   新包的 `pyappify-package.json` 必须直接提供双源, 否则去掉补丁后 China 用户会失去 GitHub 选项。
3. 保留 `update_pyappify`、`USE_RELEASE`、`.github/scripts/reuse_launcher.ps1`、启动器预发布和 SignPath 流程。
   它们用于更新或复用签名启动器。保留历史启动器下载地址和本目录的 PyInstaller 本地构建文件。

### 可选：改为一次制包

若仍希望 China ZIP 先于安装器上传 Mirror酱, 保留独立的 ChinaZIP 任务及 `.github/actions/package/action.yml`。
若接受等全部产物生成后再上传, 可将以下三个工作流中的 `./.github/actions/package` 改为直接调用
`ok-oldking/pyappify-action`, 再删除本地制包 Action。

- [build.yml](../.github/workflows/build.yml) 在每个地区的任务中沿用安装器制包参数和应用标签, 保留 Global 继承的配置。保留 `SYNC_GITHUB_REPO` 关闭时排除 Global 的逻辑。
  将 China ZIP 和索引加入汇总产物, 将 Mirror酱 发布及更新日志触发步骤移到 Release 成功后, 确保只上传 China 完整 ZIP 到 `ok-nte-zip/stable`, 避免重复上传。
- [pyappify_setup_test.yml](../.github/workflows/pyappify_setup_test.yml) 和 [signpath_test.yml](../.github/workflows/signpath_test.yml)
  同步改用上游制包步骤, 保留测试产物上传, 不触发正式发布。

### 切换前验证

在隔离环境用本地测试包验证以下路径, 不上传正式通道。

- 从最后一个带补丁的 China HTTP 版本更新到无补丁版本, 再更新一次。检查清单中的双源、用户选择、配置和插件均保留。
- 分别验证 GitHub 无 CDK 更新和 Mirror酱 更新, 并从原位置重启 `ok-nte.exe`。
- 验证 China 和 Global 的全新安装。关闭 `SYNC_GITHUB_REPO` 后确认不生成 Global 产物或下载链接。
