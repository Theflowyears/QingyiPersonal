# Legacy Console & PWA Chat Backup

本目录保留了升级「圣堂蓝白（Sanctum Laterano）」新版控制台之前（基于 commit `9328077`）的完整旧版前端备份文件：

- `console.html` — 旧版控制台主模板（当前仍在 `/admin/classic` 路由保持在线可访问）
- `chat.html` — 旧版 PWA 直连私聊模板
- `admin-login.html` — 旧版管理后台登录页
- `deployment.html` — 旧版部署与备援页面
- `static/console.css`、`static/console.js` — 旧版控制台样式与脚本
- `static/chat.css`、`static/chat.js` — 旧版 PWA 直连私聊样式与脚本

## 随时切换 / 回退方式
1. 在线访问旧版控制台：直接访问 `/admin/classic`（或在控制台 `Ctrl+K` 命令面板选择「切换旧版经典控制台」）。
2. 如需彻底回滚旧版页面：将本目录对应文件复制覆盖回 `website/` 与 `website/static/` 即可。
