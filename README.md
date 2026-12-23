# BMNR 全生态白色总看板 & 实时 mNAV 监控（零成本 GitHub Actions）

无需家里电脑开机，完全基于 **GitHub Actions + GitHub Pages + Telegram Bot** 零成本运行：

1. **`bmnreth.com` 全生态白色总看板**（`.github/workflows/bmnreth-dashboard.yml`）
   - 定时（北京时间）：**每天 06:00（盘后复盘）+ 20:45（OCC 清算最准版）**，也可在手机上随时手动触发。
   - 自动登录 `bmnreth.com/app` & `/app/options` → 提取 ETH 国库、mNAV 折价、24H RTH 权利金流、全到期日 ATM IV / 墙位 / 最大痛点 / 隔夜 `OI Chg` → 渲染 **2× 高清 PNG 长图** → 自动更新 **GitHub Pages** 并推送 **预览图 + 无损原图** 到 Telegram。
2. **`bmnrmnavtracker.com` 实时 BMNR mNAV 监控**（`.github/workflows/mnav-monitor.yml`）
   - 定时：**每 15 分钟自动巡检** `https://www.bmnrmnavtracker.com/desk` 与 `/dat-board`（公开页面，无需登录）。
   - 自动更新手机端实时监控页 `mnav.html`（含历史曲线与 7 家 DAT 同行对比），并在触发以下任一条件时立刻推送 Telegram：
     - `mNAV <= 0.78×`（深度折价提醒，可自定义）
     - `mNAV >= 1.00×`（突破平价/溢价提醒，可自定义）
     - `mNAV` 相对上次推送变动 `±0.02×` 以上（异动提醒）
     - BitMine 的 **ETH 持仓量** 或 **总股本** 发生更新（周度公告异动提醒）
     - 每 **4 小时** 一次定时播报（可设为 `0` 关闭，仅在触发阈值时通知）

---

## 3 分钟零成本部署步骤

### 第 1 步：创建 GitHub 仓库并上传代码
1. 登录 [GitHub](https://github.com) → 点击右上角 `+` → **New repository**。
2. 仓库名填 `bmnr-options-dashboard`：
   - **强烈建议选 `Public`（公开仓库）**：GitHub Actions **永久 100% 免费、不限分钟数**（且你的账号密码全部存在加密 Secrets 里，外人绝对看不到！）；
   - 如果选 `Private`（私有仓库）：每月免费 2,000 分钟，建议把 `mnav-monitor.yml` 的 cron 改成 `"2,32 * * * 1-5"`（仅交易日每 30 分钟一次）。
3. 把本目录里的 `.github/`、`scripts/`、`data/`、`docs/`、`requirements.txt`、`README.md` 上传到仓库根目录（可用网页上传或 Git 推送）。

### 第 2 步：创建 Telegram 机器人并获取 Chat ID（1 分钟）
1. 在 Telegram 搜索 **`@BotFather`** → 发送 `/newbot` → 按提示起个名字，拿到 **`Bot Token`**（形如 `123456789:ABCdef...`）。
2. 点开你刚建好的机器人，点击 **Start** 给它发一句 `hi`。
3. 在 Telegram 搜索 **`@userinfobot`** 发任意消息，拿到你的数字 **`Id`**（即 `TELEGRAM_CHAT_ID`）。

### 第 3 步：在 GitHub 填入 4 个加密 Secrets
进入你的仓库 → **Settings → Secrets and variables → Actions → Secrets → New repository secret**，添加以下 4 项：

| Secret 名称 | 填写内容 | 必填 |
|---|---|---|
| `BMNRETH_EMAIL` | 你的 `bmnreth.com` 登录邮箱 | 是（看板必需） |
| `BMNRETH_PASSWORD` | 你的 `bmnreth.com` 登录密码 | 是（看板必需） |
| `TELEGRAM_BOT_TOKEN` | 第 2 步从 `@BotFather` 拿到的 Token | 推荐（不填则只更新网页不推 TG） |
| `TELEGRAM_CHAT_ID` | 第 2 步拿到的数字 Chat ID | 推荐 |

> **可选自定义 mNAV 告警阈值**：在同页面的 **Variables** 标签页点击 **New repository variable**，可随时修改：
> - `MNAV_LOW_ALERT`（默认 `0.78`）
> - `MNAV_HIGH_ALERT`（默认 `1.00`）
> - `MNAV_STEP_ALERT`（默认 `0.02`）
> - `HEARTBEAT_HOURS`（默认 `4`，填 `0` 则只告警不定时播报）

### 第 4 步：开启 GitHub Pages（10 秒）
进入仓库 → **Settings → Pages → Build and deployment → Source**，选择 **`GitHub Actions`**。

### 第 5 步：立即测试运行！
进入仓库 → **Actions** → 分别点击：
- `BMNR bmnreth.com Full-Ecosystem Dashboard` → **Run workflow**
- `BMNR Real-Time mNAV Monitor (bmnrmnavtracker.com)` → **Run workflow**（保持勾选“立即发送一次 Telegram 播报”）

大约 1–2 分钟后：
- 你的 Telegram 就会收到高清长图 + 实时 mNAV 提醒！
- 手机浏览器收藏以下两个永久网址即可随时查看：
  - **期权全生态总看板**：`https://<你的GitHub用户名>.github.io/bmnr-options-dashboard/`
  - **实时 mNAV 监控页**：`https://<你的GitHub用户名>.github.io/bmnr-options-dashboard/mnav.html`
  - **最新 2× 高清长图直链**：`https://<你的GitHub用户名>.github.io/bmnr-options-dashboard/latest.png`
