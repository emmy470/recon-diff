# 桌面版（Windows / Linux / macOS）

`recon-diff` 提供独立的桌面窗口程序：**不需要安装 Python**，解压 / 下载后直接打开图形界面完成对账、查看差异与归因、导出报告。界面与命令行共用同一套引擎、归因规则与口径，支持双表对比、多方对比、基线对比与周报汇总，以及表格数据块识别；全程在本机读写文件，不发起网络请求、不收集遥测。

## 下载与校验

从 [GitHub Releases](https://github.com/emmy470/recon-diff/releases) 下载对应平台的文件（以下以 `0.5.1` 为例，实际文件名随版本号变化）：

| 平台 | 文件 | 说明 |
|---|---|---|
| Windows 10 / 11 x64 | `recon-diff-0.5.1-windows-x86_64-gui.exe` | 双击打开图形界面，不弹控制台黑框 |
| Windows 10 / 11 x64（命令行） | `recon-diff-0.5.1-windows-x86_64.exe` | 同一 Release 附带的控制台版，供批处理 / CI 使用 |
| Linux x64 | `recon-diff-0.5.1-linux-x86_64-gui.tar.gz` | 解压得到可执行文件，需系统提供 Tk 运行库 |
| macOS Apple Silicon | `recon-diff-0.5.1-macos-arm64-gui.tar.gz` | 解压得到 `recon-diff.app` |
| macOS Intel | `recon-diff-0.5.1-macos-x86_64-gui.tar.gz` | 解压得到 `recon-diff.app` |

同一 Release 附件还包含 `SHA256SUMS.txt`（汇总所有桌面产物的 SHA-256）。下载后建议校验：

```powershell
# Windows PowerShell
Get-FileHash .\recon-diff-0.5.1-windows-x86_64-gui.exe -Algorithm SHA256
```

```shell
# Linux
sha256sum -c --ignore-missing SHA256SUMS.txt

# macOS
shasum -a 256 -c --ignore-missing SHA256SUMS.txt
```

## 使用方法

1. 双击 `recon-diff-0.5.1-windows-x86_64-gui.exe`（Windows）或 `recon-diff.app`（macOS）；Linux 解压后在终端执行一次 `./recon-diff-0.5.1-linux-x86_64-gui`（或创建桌面快捷方式）。
2. 在窗口顶部「对账模式」下拉框选择模式；模式切换后输入区只显示该模式所需字段：
   - **双表对比**（默认）：选择或填写左侧报表、右侧报表、配置文件（可选）、主键列与值列、容差、主键模式与引擎。CSV / TSV / XLSX 直接可选；Parquet 与 `.duckdb` / `.ddb` 也可选，数据库需填写表名或视图名。`左表数据块` / `右表数据块` 留空即可自动识别或沿用配置，也可显式填写 `auto` / `none` / 序号 / A1 坐标（如 `C3`），用于不从第 1 行、第 1 列开始放置数据的表格。
   - **多方对比**：在「参与方输入」填写 `NAME=路径`（多个用 `;` 分隔，或点「添加文件…」逐个添加），设置主键列与可选值列；勾选「按数据块对账（--by-block）」后，可填写数据块列覆盖（如 `F4=sku`、`F4=qty`，多个用 `;` 分隔），按相同坐标的数据块对齐比较；存在含数据但表头无效（空列名 / 重复列名）的区域时会弹窗报错并标明参与方、工作表与坐标，不再静默跳过。不勾选时可通过「数据块」指定单个参与方的数据块。
   - **基线对比**：分别选择旧快照与新快照 `diff-result.json`（来自 compare 导出产物）。
   - **周报汇总**：填写 `LABEL=路径`（多个用 `;` 分隔，或点「选择快照…」逐个添加），或选择快照目录递归扫描 `diff-result.json`；至少需要 2 份快照。
3. 点击运行按钮（快捷键 `F5` 或 `Ctrl+Enter`）。双表模式完成后看板展示 6 张卡片：差异合计 / 新增 / 缺失 / 变更 / 总差额 / 解释率，并给出差异行构成比例条；其他模式会按语义切换卡片标题并展示摘要。
4. 双表模式在「归因结论」标签页查看按解释金额排序的候选归因与残差，在「差异清单」标签页搜索、按类型过滤，选中任意一行可在右侧详情面板查看指标块、说明与证据 JSON。多方 / 基线 / 周报模式会自动切到「报告正文」标签页显示完整 Markdown 报告，右侧详情面板同步展示摘要。
5. 点击「导出四件套…」（双表模式，`Ctrl+E`）写出 `report.md`、`report.html`、`diff.xlsx`、`diff-result.json`；其他模式按钮为「导出三件套…」，写出对应命令的 Markdown / HTML / JSON 报告。点击「打开 HTML 报告」用系统默认浏览器查看单文件报告。

也可以用命令行带参数打开同一个界面：

```shell
recon-diff gui --left examples/gmv-recon/left.csv --right examples/gmv-recon/right.csv --config examples/gmv-recon/config.yaml
```

## 表格预览

此功能在 `main` 开发版中，v0.5.1 安装包尚未提供。从仓库根目录安装源码后，用[合成日报](../examples/blocks-recon/README.md)试用：

```shell
python -m pip install -e .
recon-diff gui --left examples/blocks-recon/left.xlsx --right examples/blocks-recon/right.xlsx
```

同时预填左右表但不传 `--config` 时，启动后先预览；一并传入配置时仍自动对账。

1. 在「双表对比」或「多方对比」下选择至少一份文件，点「表格预览」。不用先填主键。左侧按来源列出工作表、范围、数据行数和状态。范围含表头，行数不含表头。示例的 `日报` 有 `B4` 和 `F4` 两块，左表每块 3 行，右表每块 2 行。
2. 单击一行查看该块的列名和样本，**不会改变对账使用的数据块**。单块模式的「当前」由表单数据块、YAML 配置或默认自动识别决定。多方勾选「按数据块对账」时，预览列出各方的所有有效块和异常区域，不预判是否对齐。
3. 在右侧下拉框切换 XLSX 工作表。**切换工作表会影响正式对账**，只重置该来源的旧块设置，改为自动识别；可再次在表单填写坐标或序号。更换文件会清除该来源手动选的工作表和数据块，双表模式再按配置或默认值读取。文件路径不变但内容更新时点「刷新」。不改写原表或 YAML。
4. 单击「异常」行查看原因。例如 `日报 · F4:G5：列名重复: id` 表示应先修正该区域的表头。空工作表或配置指定的工作表不存在时，可在下拉框改选其他工作表。一个文件出错不影响查看另一个文件的有效区域。
5. 补齐主键等参数后按 `F5` 运行；只想查看上次结果则点「返回看板」。预览不生成报告，预览期间不能导出上次结果。

预览和正式对账使用同一套本地读取器。样本每块最多显示前 8 行、前 48 列，单元格文字超过 160 个字符以省略号收尾；「列名」栏可横向查看完整列名。行数来自全量读取，不是按样本估算。XLSX 在内存中识别；CSV / TSV 按逻辑记录计算范围，字段数错误按原文件物理行定位；Parquet / DuckDB 按整表展示，需安装 `[duckdb]` 依赖。大文件会在后台读取，换文件后只显示最新预览。

## 桌面自检

安装 Python 包后可运行以下命令。两项检查都需要可用的图形显示，检查结束后自动退出。

```shell
recon-diff gui --check-runtime
recon-diff gui --self-test
```

- `--check-runtime` 创建并关闭一个隐藏窗口，成功时显示 Tk 版本。
- `--self-test` 在真实 Tk 窗口中使用内置合成样例，依次检查双表对账、看板与差异详情、筛选、复制、报告导出与打开、数据块对比、同位置多方对账、基线、周报及配置模板。开发版还检查多块预览、切换工作表、异常定位和更换文件。自检在临时目录生成文件，在内存中核对复制内容。
- 成功返回 `0`，完整自检在终端输出「桌面流程自检通过」。失败返回 `2`，终端显示具体原因。Linux 服务器可用 `xvfb-run -a recon-diff gui --self-test` 提供虚拟显示。

独立桌面程序直接接受 `--check-runtime` 和 `--self-test`。例如 Windows PowerShell 可执行下面的命令查看自检退出码，失败时查看启动日志。常规启动支持 `--left`、`--right` 和 `--config`，可用 `--version` 查询版本。

```powershell
$check = Start-Process -FilePath .\recon-diff-0.5.1-windows-x86_64-gui.exe -ArgumentList '--self-test' -WindowStyle Hidden -Wait -PassThru
$check.ExitCode
```

## 无黑框与控制台说明

- Windows 的 GUI 版是 Windows GUI 子系统程序（PE subsystem = 2），双击只出现窗口，不会弹出黑色命令行窗口；命令行版是控制台子系统程序（PE subsystem = 3），两者分开命名。
- 启动失败时 GUI 版不静默消失：会写入诊断日志并向用户显示错误信息。日志位置：
  - Windows：`%LOCALAPPDATA%\recon-diff\startup-error.log`
  - macOS：`~/Library/Logs/recon-diff/startup-error.log`
  - Linux：`$XDG_STATE_HOME/recon-diff/startup-error.log`（未设置时为 `~/.local/state/recon-diff/startup-error.log`）

## 平台说明与已知限制

### Windows

- 未购买代码签名证书，首次运行可能出现 SmartScreen 提示：点击「更多信息」→「仍要运行」，并对照 `SHA256SUMS.txt` 核对哈希。
- GUI 版只带窗口子系统；需要在 PowerShell / 计划任务里调用时使用同版本的 `-x86_64.exe` 命令行版。

### macOS

- 发行包未做 Apple 开发者签名与公证，首次打开可能被 Gatekeeper 拦截：在 Finder 中右键点击 `recon-diff.app` →「打开」→ 确认打开；或在终端执行 `xattr -dr com.apple.quarantine /path/to/recon-diff.app` 后再打开。
- Apple Silicon 与 Intel 分别构建（`arm64` / `x86_64`），不提供通用二进制；请按「关于本机」选择对应包。

### Linux

- 仅提供 x86_64 版本，需要系统提供 Tk 8.6 运行库：Debian / Ubuntu 执行 `sudo apt-get install -y libtk8.6`，Fedora / RHEL 执行 `sudo dnf install -y tk`。
- 无显示环境（服务器 / CI）可用 `xvfb-run -a ./recon-diff-0.5.1-linux-x86_64-gui --self-test` 做冒烟验证。

### 通用

- 桌面发行版在构建时安装了 `[exe,fuzzy,duckdb]`：内置 fuzzy 主键匹配与 Parquet / DuckDB 读取能力，无需另装 Python。
- 桌面版不会上传数据，也不提供自动更新；新版本请回到 Releases 页面下载并再次核对 `SHA256SUMS.txt`。

## 从源码构建

PyInstaller 不支持交叉编译，三个平台需在对应宿主系统上原生构建。仓库工作流 [.github/workflows/desktop-build.yml](../.github/workflows/desktop-build.yml) 在推送 `v*` tag 或手动触发时执行四目标构建：

| 目标 | Runner | Artifact |
|---|---|---|
| Windows x64 | `windows-latest` | `desktop-windows-x86_64`（GUI exe + CLI exe + `SHA256SUMS-windows-x86_64.txt`） |
| Linux x64 | `ubuntu-22.04` | `desktop-linux-x86_64`（`-gui.tar.gz` + 清单；另在 Ubuntu 22.04 / 24.04 上 `verify-linux` 复验） |
| macOS arm64 | `macos-15` | `desktop-macos-arm64`（`recon-diff.app` 的 tar.gz + 清单） |
| macOS x86_64 | `macos-15-intel` | `desktop-macos-x86_64` |

本地构建步骤：

```shell
python -m pip install -e ".[exe]"
python scripts/build-desktop.py
```

- 默认输出到 `dist/desktop/`，可用 `--output-dir` 指定目录；脚本拒绝覆盖已存在的产物。
- `[exe]` 仅在构建期需要：`pillow>=10`（生成图标）与 `pyinstaller>=6.22`；运行期依赖全部打包进可执行文件。
- Windows 产物：`recon-diff-<version>-windows-x86_64-gui.exe`（GUI 子系统）与 `recon-diff-<version>-windows-x86_64.exe`（控制台子系统），并校验 PE subsystem 与 `--version`。
- Linux 产物：`recon-diff-<version>-linux-x86_64-gui.tar.gz`，单成员 tar.gz，解压后权限 `755`。
- macOS 产物：`recon-diff-<version>-macos-<arch>-gui.tar.gz`，包含 `recon-diff.app`（`CFBundleIdentifier` 为 `io.github.emmy470.recon-diff`，启用高分辨率）。
- 每个平台生成 `SHA256SUMS-<system>-<arch>.txt`。

### 图标与品牌资源

矢量源文件是 `assets/logo.svg`；`scripts/generate_logo.py` 用 Pillow 按同一几何重绘并输出全部位图资产（无需 SVG 工具链）：

```shell
python scripts/generate_logo.py
```

| 输出 | 用途 |
|---|---|
| `assets/logo.png`（512×512） | README / 文档展示 |
| `src/recon_diff/assets/icon.png`（256×256）与 `icon.ico`（16–256 多尺寸） | 窗口图标，随 wheel 分发 |
| `packaging/recon-diff.ico` | Windows exe 图标 |
| `packaging/recon-diff.icns` | macOS `.app` 图标（含 512 / 256 / 128 / 64 / 32 / 16） |

## 发布流程（维护者）

1. 推送 annotated tag `vX.Y.Z`，`desktop-build.yml` 自动构建四目标并上传 artifact（含各平台 `SHA256SUMS-*.txt`）。
2. 创建 GitHub Release（`publish.yml` 会把 wheel / sdist 发布到 PyPI 并附到 Release）。
3. 在该 tag 的 `desktop-build.yml` 运行成功后，手动触发 [.github/workflows/attach-desktop-release.yml](../.github/workflows/attach-desktop-release.yml)，输入 `tag` 与该次构建的 `desktop_run`（运行 ID）：工作流校验 annotated tag、构建运行、artifact digest 与各平台清单，下载并汇总生成 `SHA256SUMS.txt`，上传全部桌面产物到 Release，再逐个核对附件的 digest 与大小。

若只有 macOS 长时间未获运行器，可手动勾选 `skip_queued_macos`（默认关闭）。Windows、Linux 及两项 Ubuntu 复验必须全部成功。只跳过仍在排队或未分配运行器就被取消的 macOS 架构，构建失败仍会阻止上传。发布说明应列出实际可用的平台。四个目标全部成功后，用默认设置重新执行附件流程，补齐桌面包并更新校验清单。
