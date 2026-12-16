# PS5 Payloads Index (zhudashan)

自用的 PS5 插件上游索引，把官方镜像（ps5-payloads-mirror）与各插件作者自己的 GitHub Release 合并为一份 `payloads.json`。

- `payloads.json`：上游索引（兼容官方镜像格式，含 `github` 段记录各 GitHub feed 的检查结果）
- 由 GitHub Actions（`.github/workflows/sync-index.yml`）每 6 小时自动同步并推送，随后由 GitHub Pages 发布：
  `https://zhudashan.github.io/ps5-plugin-index/payloads.json`
- 每次同步检查每个插件的 GitHub Release（`/releases/latest`）：
  - `scripts/catalog.json` 是 ps5-manage 插件库的目录快照，条目里的 `github` 字段（`owner/repo`）决定查哪个作者仓库
  - 官方镜像里新出现的插件会从 `source_direct` / `source` 自动解析作者仓库并直接监测，无需改文件
  - 非官方新插件（如本地自建插件）：在 `scripts/catalog.json` 的 `payloads` 里加一条带 `id`、`name`、`github` 的记录，下一次同步就会查询它的 Release 并追加进索引
- 同步在 GitHub Actions 内用内置 `GITHUB_TOKEN` 访问 API，配额充足；作者发新 Release 后最多 6 小时更新
- 没有变化时不会产生提交；（`workflow_dispatch` 可手动触发，推送 `scripts/**` 时会强制刷新 `updated_at`）
