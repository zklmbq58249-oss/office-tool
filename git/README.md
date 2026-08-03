# OfficeFlow 2.0 本地办公格式转换工具

OfficeFlow 是面向 Windows 10/11 的 Fluent 风格桌面工具。图片、PDF 和 Office 文档全部在本机处理，不需要登录，也不会上传文件。

## 功能

| 工具 | 输入 | 输出与选项 |
| --- | --- | --- |
| 图片格式转换 | JPG、PNG、WebP、BMP、TIFF | JPG、PNG、WebP、BMP、TIFF；品质与透明背景 |
| 图片转 PDF | 一张或多张图片 | 合并或逐个输出；原图、A4、A3 与边距 |
| PDF 转图片 | PDF | PNG/JPEG；150/200/300 DPI 与页面范围 |
| PDF 合并 | 两个以上 PDF | 拖动调整顺序，输出一个 PDF |
| PDF 拆分 | 一个 PDF | 每页拆分，或按 `1-3,4-6,8` 范围分组 |
| Office 转 PDF | PPT、Word、Excel | 调用本机 Microsoft Office 批量导出 |

PDF 工具暂不处理加密文件。拆分或合并可能使数字签名、交互表单和部分书签信息失效，程序会在执行前提示。

## 使用安装版

1. 运行 `release\OfficeFlow-Setup.exe`。
2. 保持“创建桌面快捷方式”选中并完成安装。
3. 双击桌面的 **OfficeFlow**。
4. 先选择工具，再拖入文件、调整参数并加入任务。
5. 在底部任务中心查看进度、重试失败任务或打开输出。

安装版包含 Python 和全部运行库，目标电脑不需要另装 Python。Office 转 PDF 仍要求电脑安装相应的 PowerPoint、Word 或 Excel。

## 从源码运行

开发环境使用 Python 3.12 x64：

```powershell
& "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe" -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv\Scripts\python.exe app.py
```

也可在 Windows 文件资源管理器中双击 [`启动 OfficeFlow.bat`](./启动%20OfficeFlow.bat)。在 Codex 文件列表中单击 `.bat` 只会预览文本，不会执行。

## 安全与输出规则

- 文件全程留在本机。
- 同名文件自动添加 `(1)`、`(2)`，不会静默覆盖。
- 多输出任务进入独立的 `_pages` 或 `_split` 文件夹。
- 图片和 PDF 转换先写临时文件，成功验证后再提交。
- 加密、损坏、格式不匹配和无权限目录会显示明确错误。
- Office 任务串行执行，避免多个 COM 进程争抢资源。

## 开发与构建

运行测试：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

构建应用和安装程序：

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

构建流程使用 PyInstaller `onedir --windowed`，然后由 Inno Setup 生成 `release\OfficeFlow-Setup.exe`。

主要模块：

```text
format_converter/domain.py       统一任务、状态、参数和错误
format_converter/operations.py   六类转换器与注册表
format_converter/qt_ui.py        PySide6 Fluent 界面和任务队列
format_converter/qt_theme.py     设计令牌与 Qt 样式
format_converter/converter.py    Office COM 兼容转换层
scripts/office_to_pdf.ps1        Office PDF 导出桥接
```

界面规范见 [`docs/design-guideline.md`](./docs/design-guideline.md)，发布说明见
[`RELEASE_NOTES.md`](./RELEASE_NOTES.md)，测试结果与验证边界见
[`docs/test-results.md`](./docs/test-results.md)。
