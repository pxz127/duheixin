# duheixin

《夺黑心》非遗滚灯竞技原型 的更新源仓库。

- `version.json` —— 客户端每次启动读取，用来判断有没有新版本
- `duolan_app.py` —— 最新主程序（纯代码更新只下发这个文件）

`version.json` 字段：`version` 版本号（必须递增）、`kind` 为 `code` 或 `full`、
`url` 下载地址、`size` 字节数、`sha256` 校验值、`notes` 一句更新说明。