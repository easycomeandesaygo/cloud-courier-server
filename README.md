# 《云海信使》7.0 在线联机与云存档服务端 (Cloud Courier Online Server)

零第三方依赖 Python 3 (`asyncio` + `sqlite3` + `RFC-6455 WebSocket`) 实时联机匹配、6 位跨网房、全服天梯榜、云存档及微信/QQ OAuth2 授权服务端。

## Render 免费部署步骤
1. 在 Render 控制台点击 **New + → Web Service**（或 **Blueprint**）。
2. 连接本 GitHub 仓库，Runtime 选择 **Docker**，套餐选择 **Free ($0/month)**。
3. 部署完成后复制生成的 `https://xxxx.onrender.com` 地址填入《云海信使》客户端「⚙️ 云服网关设置」（或写入默认网关重新打包 APK）。
4. 访问 `https://xxxx.onrender.com/api/status` 返回 `{"ok": true, ...}` 即表示云服已在线就绪。
