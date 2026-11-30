# GitHub 上云操作清单（场景一 · 设备维修助手）

## 当前实际状态（2026-11-30）

| 项目 | 实际值 |
| --- | --- |
| 仓库 | `ZY-ko/AI-Agent`（Public） |
| 仓库地址 | `https://github.com/ZY-ko/AI-Agent.git` |
| zip 下载地址 | `https://github.com/ZY-ko/AI-Agent/archive/refs/heads/main.zip` |
| 上传方式 | 你在 GitHub 网页用「Add file → Upload files」上传 |
| 已验证 | HTTP 200、application/zip、解压顶层目录 `AI-Agent-main` |

### 网页上传时发现并已修复的问题

网页上传只传了 7 个子目录，**漏掉了根目录的 3 个文件**：

- `generate_data.py` —— 云端 `initShellCommand` 依赖它生成 5 张 CSV，缺了沙箱会启动失败
- `README.md`
- `工作台使用说明.md`

已用增量推送补齐（未覆盖你网页上传的提交历史）。**推送后重新下载 zip 才会包含这些文件。**

如果以后再用网页上传，务必确认根目录文件也在（在上传页把 `generate_data.py` 拖进去）。

---

## 一、以后代码更新怎么推（在你自己的终端）

```bash
cd D:/MyVision/First_Agent
git fetch origin
git checkout cloud          # 基于远程 main 的分支，已补齐缺失文件
# 改完代码后：
git add -A
git commit -m "说明这次改了什么"
git push origin cloud:main
```

推送时若弹浏览器登录 GitHub，点 **Authorize** 即可。凭据管理器会记住登录状态。

验证：`https://github.com/ZY-ko/AI-Agent/archive/refs/heads/main.zip` 下载后，zip 里应有 `AI-Agent-main/generate_data.py`。

---

## 二、Manifest 已按真实地址填好

`deploy/manifest.example.json` 中的关键项：

```json
"downloadUrl": "https://github.com/ZY-ko/AI-Agent/archive/refs/heads/main.zip",
"initShellCommand": "cd $(dirname $(find /workspace -name generate_data.py | head -1)) && python generate_data.py"
```

`initShellCommand` 用 `find` 动态定位而不是写死 `/workspace/scenario1`，是因为 GitHub zip 解压后顶层目录是 `AI-Agent-main`，不是 `scenario1`。

---

## 三、接下来在企业后台做什么

接着做 `WorkBuddy企业智能体上云手册.md` 的步骤 2～8：

1. 新建 Agent，粘贴 `agent/system_prompt.md` 全文
2. 配 MCP：`/workspace/AI-Agent-main/platform/mcp_server.py`（若实际路径不同，按 Test Run 报错调整，或用 `find` 动态定位）
3. Manifest 里粘贴修改后的 `deploy/manifest.example.json`
4. 发布 → Test Run，输入演示请求 `C4车间注塑机报警，请抽出故障排序并给出维修工单。`
5. 验证通过后，接入 → API 集成，拿企业 API Key

**API 集成的具体地址与报文格式**：官方文档未公开，需到后台「接入 → API 集成」页查看，不要凭猜测填写。

---

## 四、常见问题

| 现象 | 处理 |
| --- | --- |
| zip 里没有 `generate_data.py` | 补齐的推送还没生效；确认 `git push origin cloud:main` 成功后重新下载 |
| zip 地址打不开 | 确认仓库仍是 Public；Private 仓库的 archive 链接需要 token |
| MCP 工具没出现 | 路径写错了；先看 Test Run 报错里的实际目录，再调整 `args` |
| 沙箱报找不到脚本 | `initShellCommand` 路径不对；用手册里的 `find` 动态定位版本 |
| push 要求输入用户名密码 | 用浏览器授权（credential manager 已启用）；不要手动输密码 |
| 提示 remote already exists | 执行 `git remote set-url origin https://github.com/ZY-ko/AI-Agent.git` |
