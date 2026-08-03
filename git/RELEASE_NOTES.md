# OfficeFlow 2.0.0

发布日期：2026-07-30

## 主要更新

- 使用 PySide6 Widgets 重构为 Fluent 风格桌面界面。
- 新增图片互转、图片转 PDF、PDF 转图片、PDF 合并和 PDF 拆分。
- 保留 PowerPoint、Word、Excel 转 PDF。
- 新增串行任务队列、进度、取消、重试、打开输出和复制诊断。
- 同名输出自动编号；整个批量任务先写入隔离暂存区，全部成功后提交，失败、取消或提交异常时自动回滚。
- Office 转换超时会删除部分输出，Word、Excel、PowerPoint 真实导出路径均已验证。
- 所有功能完全在本机运行，不登录、不上传文件。
- 提供不依赖系统 Python 的 Windows x64 安装包和桌面快捷方式。

## 已知限制

- Office 转 PDF 需要电脑已安装对应的 Microsoft Office 应用。
- 首版不支持密码 PDF、OCR、PDF 转 Office、云上传或深色主题。
- PDF 合并或拆分后，不保证保留数字签名、表单、附件和全部书签。
- 当前发布安装包未使用商业代码签名证书，Windows 可能显示“未知发布者”提示。

## 安装包

- 文件：`release/OfficeFlow-Setup.exe`
- SHA-256：`4564684610BE6C6D503CA66AD174FFF7E3B009C2A56E8573162EA04F5EACDF32`
