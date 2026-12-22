# <img src="src/organizer/web/static/lpo.svg" width="36" alt=""> LPO · Local AI Photo Organizer

在 Windows 11 上用本地 AI 整理照片、截图、插画和学习资料。LPO读取指定文件夹，给出分类和标签建议，让你在浏览器里核对，再按确认结果复制或移动文件。

**源码版临时文件**　重启后，图库、确认执行的扫描和 AI 识别使用程序目录下的 `.local-index/runtime-cache` 存放 Python 临时文件和常用 AI 缓存。要避开系统盘，请从非系统盘的本地可写目录运行 LPO。原图仍在来源目录读取。浏览器、驱动和系统分页可能另有磁盘活动。

**首次安装需要联网，日常识别在本机运行。** 扫描与分析不会移动原图。当前版本保留人工确认，尚未验证 95% 分类精确率。

[新用户使用说明](使用说明.md) · [快速开始](#快速开始) · [中文手册](docs/中文使用手册.md) · [更新日志](CHANGELOG.md) · [项目交接与进度](docs/项目交接.md) · [维护与恢复](docs/项目维护说明.md) · [测试与性能](#测试与性能)

## 快速开始

### Windows 单文件版 v2.0.2

将 **LPO-2.0.2-win-x64.exe** 放在本地可写短路径，核对同名 .sha256 校验值。双击启动，无需预装 Python。首次联网下载依赖与约 5.8 GB 基础模型，建议预留 20 GB，图库、备份和可选 4B 另计。EXE 未签名。数据与运行环境保存在同级 ShiGuang-v1。安装失败可先使用基础图库。

**从 v2.0.0 或 v2.0.1 升级**　备份并退出旧版，将新 EXE 放在旧版旁运行。首次运行会更新界面和手册，保留 SQLite v6、模型和审核结果。

**从 v1.x 升级**　先备份数据库，退出旧版，独立保存旧 EXE 和完整 ShiGuang-v1。将新版放在旧 EXE 旁运行，复用已有环境与模型。进入图库时自动校验备份并升级至 SQLite v6。旧分类只可主动导入为建议。回退请用升级前独立目录，已发生的移动需要先对账。详见[中文手册](docs/中文使用手册.md)。

从源码自行打包时，在带 Tcl/Tk 的标准 Python 3.14 x64、Pillow、pip、Git 和 .NET Framework 4.8 环境中运行 `.venv\Scripts\python.exe packaging\build.py`，成品位于 `dist\`。构建时可用 `--wheels 目录` 指向本地基础依赖 wheel。运行 `.venv\Scripts\python.exe tests\exe_smoke.py` 检查成品。源码 ZIP 不含构建产物。

仅在修改 [SVG 图标](src/organizer/web/static/lpo.svg) 后，使用装有 Playwright 和 Edge 的开发环境运行 `.venv\Scripts\python.exe packaging\render_icon.py`，同步生成 [Windows 图标](packaging/lpo.ico)。

### 1. 准备环境（源码版）

| 项目 | 要求或说明 |
| --- | --- |
| 系统 | Windows 11 x64，使用可写的本地文件夹 |
| Python | 3.14 64 位，含 `py` 启动器和 Tcl/Tk |
| 显卡 | 优先使用 NVIDIA CUDA，实测 RTX 3070 8 GB。显存不足时会缩小批次、降低复判分辨率或回退至 CPU |
| 磁盘 | 建议预留 20 GB 用于环境、依赖和模型，图库、整理副本及数据库备份另计 |
| 浏览器 | 使用系统默认浏览器，已在 Microsoft Edge 测试 |

### 2. 安装并启动（源码版）

1. 在 GitHub 仓库页面选择 **Code → Download ZIP**，解压到本地。请勿直接在压缩包中运行。
2. 打开含有 `install.bat` 和 `start.bat` 的文件夹。首次安装双击 **`install.bat`**，核对提示后按 **Y**。脚本会创建独立 Python 环境，安装依赖，下载并校验约 5.8 GB 的模型。
3. 看到“检查通过”后双击 **`start.bat`**。输入 **2** 并按回车，打开目录设置。以后直接按回车即可进入图库。
4. 保留黑色窗口。关闭浏览器后，双击项目文件夹里的 `返回LPO图库.url` 回到同一服务。找不到链接时双击 `重新打开LPO.bat`。快捷方式含本机会话地址，请勿分享或打包。

首次使用建议双击解压目录中的 **[第一次使用请看这里.html](第一次使用请看这里.html)**，跟着截图练习。GitHub 网页会显示 HTML 源码，请在本地打开。

源码升级请保留 .local-index、.stage8、weights 及 .venv 的独立备份，旧版退出后再升级。不要将源码版和单文件版数据直接混用。

## 五步整理

在工作台点缩略图看详情，点左上角圆圈多选。窗口较窄时，用顶栏下方的「筛选与工具」「图库」「图片详情」切换视图。界面使用本地图标和系统字体。

![工作台中的合成样本](docs/确认工作台示例.png)

**连续判图**　在确认工作台点「沉浸选图」。按空格确认并前进，按 Q 停下改选，按 1–9 选标签，或按 N 输入新标签并回车。默认每 20 张后台写入，可设 1–100 张。Ctrl + S 立即保存，Esc 正常退出并保存余量。

1. 建立索引，选多个来源和一个结果根目录。确认扫描后可先浏览和手工标注。
2. 在「分类方案」选择、复制或新建方案，设置模型、候选标签、说明和排除条件。需要推荐时展开「随机抽样与分类推荐」，指定索引和张数（1–3000 张），点「随机抽样」再点「推荐候选分类」。勾选后可生成新方案草稿或添加到当前方案。展开「提示词示例」可分别复制识别说明和排除条件，再粘贴到对应标签。区分归档与仅搜索，按优先级设置多级子目录。点击「保存方案」，保存不会启动识别。
3. 在「AI 识别」选择已保存的方案、运行模式和索引，核对预览后启动。继续或重试历史任务时沿用原方案快照。
4. 按目录核对，逐张或跨页整组确认。E / P 同时保存所选标签及唯一目标，Q 否认建议，Delete 暂存待删除。无匹配请补选，额外建议默认不采纳。已确认图片需显式重审。
5. 文件整理默认移动。首次确认创建校验副本，再次确认完成移动才移除来源。主动选择仅本批一次确认会在校验后立即移除对应来源。复制保留来源。请核对实际路径、重名和跳过项，记录中可撤销。

**另行备份原图。** 数据库快照不含图片。待删除为独立手动暂存区，需预览和授权，软件不自动清空。

## 其他能力

- 多目录增量扫描和深度复核，支持 JPEG、PNG、WebP、GIF、HEIC、DNG、RAW 等，读取可用 EXIF。格式限制见手册。
- 保留标签管理、相同副本及相似样本的人工反馈、中文语义与以图搜图、日期筛选、Furry、OC 候选分组和查重。
- 分类和重复清单可在本机导出 HTML 与 CSV。操作前备份，移动与复制保留日志及撤销入口。
- [首次练习](第一次使用请看这里.html) · [升级方案](docs/V2升级计划.md) · [验收结果与限制](docs/V2验收报告.md)

## 本地模型与隐私

- [SigLIP 2 Base](https://huggingface.co/google/siglip2-base-patch16-224) 负责第一轮分类和图像特征。[Qwen3-VL-2B-Instruct](https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct) 负责疑难复判，选为标签模型时还会看图挑选内容标签。可选的 [Qwen3-VL-4B-Instruct](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct) 接替 2B 完成选标签与复判，使用 bitsandbytes 量化语言层。模型交替载入，详见[基础校验清单](src/organizer/ai/weights.json)和 [4B 校验清单](src/organizer/ai/qwen4.json)。
- 安装程序从 PyPI、PyTorch 和 Hugging Face 获取依赖及模型。日常分析不调用在线视觉 API，不上传图片、缩略图、EXIF 或向量。软件不使用 OCR，无法按截图里的文字检索。
- 「筛选与工具 → 电源管理」可查看 NVIDIA 即时读数，选择「最高性能优先」或「恢复默认」。设置按程序名匹配，可能影响其他同名 Python 程序，重启后仍保留。程序不会自行切换。建议先用默认模式比较同一批样本的识别耗时。
- 审核服务只监听本机 `127.0.0.1` 的随机端口。启动 start.bat 时会初始化或升级索引，升级前自动备份。标题下的本机网页地址在窗口开启期间有效，请勿分享。回车进入工作台，**3** 打开分类方案，**11** 打开任务中心，**13** 检查离线环境，**14** 校验数据库，**12** 退出服务。
- 「筛选与工具 → 清理方案与标签」可勾选旧方案和内容标签，从选项列表中移除，之后也可恢复。仅保存方案不会把新分类加入公共标签库。
- 「筛选与工具 → 备份恢复」可跨页勾选后点「删除所选」，或点「删除全部」清理列表中所有备份。确认后永久删除快照，不影响当前索引和原图。
- 在确认工作台的「筛选与工具」中选择「清除全部标签」可预览影响范围。确认后先备份，再清除整个在线图库（回收站除外）的标签、当前 AI 建议和关联归档目标。不会删除或移动原图。
- `.local-index/` 含图库路径、向量、审核记录、快照和报告，`.stage8/` 含盲评文件摘要及人工答案。两者都属于私人数据。分享项目时也要检查另行导出的 HTML 和 CSV 文件。

## 测试与性能

运行环境、回归与实际测量见[本地验收报告](docs/V2验收报告.md)。模拟索引、重复样本吞吐、独立准确率分别评价。盲评真值不足，未宣称精确率达标。

开发者可在项目根目录用 PowerShell 运行以下命令。先完成安装。

```powershell
$env:PYTHONPATH = "src"
$env:PYTHONUTF8 = "1"
.venv/Scripts/python setup_local.py --check
.venv/Scripts/python -m unittest discover -s tests -p test_validation.py
```

完整回归另需以下公开测试文件。仓库不附带这些原始图片，使用时请遵守各来源的许可条款。

| 文件来源 | 放置位置（相对项目根目录） |
| --- | --- |
| [PyTorch 示例图片](https://github.com/pytorch/hub/blob/master/images/dog.jpg) | `dog.jpg` |
| [scikit-image 示例图片](https://github.com/scikit-image/scikit-image/blob/v0.22.0/skimage/data/astronaut.png) | `astronaut.png` |
| [rawpy 测试样本](https://github.com/letmaik/rawpy/tree/main/test) | `rawpy-main/test/RAW_CANON_5DMARK2_PREPROD.CR2` |

```powershell
.venv/Scripts/python -m unittest discover -s tests
```

浏览器测试另需 Edge 和 Playwright。详见[维护说明](docs/项目维护说明.md)。请勿将真实相册用作自动化测试目录。

## 项目结构

```text
src/organizer/
  ai/          模型校验、推理、分类规则和报告
  web/         本机服务与 HTML 审核页面
  search/      语义检索和重复检查
  oc/          角色聚类与人工分组
  organize/    文件操作、撤销和数据库快照
  validation/  隔离抽样、盲评和指标统计
  *.sql        SQLite 初始化与升级脚本
tests/         自动化测试与可选实机验证
docs/          需求、架构、使用手册及阶段报告
phase0/        早期技术验证脚本，日常使用无需执行
```

更多设计资料见 [产品需求](docs/PRD.md)、[技术架构](docs/技术架构设计.md)、[数据库设计](docs/04-数据库设计.md) 和 [需求追踪矩阵](docs/08-追踪矩阵.md)。

## 引用与致谢

感谢原项目所引用作品的创作者。

## 许可

项目暂未指定开源许可证。模型权重、第三方依赖及示例素材分别遵循其原始许可。
