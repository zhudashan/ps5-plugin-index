# PS5 Payloads Index (zhudashan)

自用的 PS5 插件上游索引，把官方镜像（ps5-payloads-mirror）与自选 GitHub 发布源合并为一份 `payloads.json`。

- `payloads.json`：上游索引（兼容官方镜像格式，含 `github` 段记录各 GitHub feed 的检查结果）
- 由 `zhudashan/ps5-manage-gai-` 服务器上的同步脚本（每 6 小时）自动更新并推送
- 官方新插件/新版本与 GitHub feed 新版本会自动合并进来
