# GitHub 上云操作清单（场景一 · 设备维修助手）

本机仓库已初始化并完成首次提交（`7ae0195`，43 个文件）。
下面分三段：**你在 GitHub 网页做** → **你在终端做** → **回填 Manifest**。

---

## 第一段：在 GitHub 网页创建仓库

1. 浏览器打开：<https://github.com/new>
2. **Repository name** 填：`scenario1-maintenance-agent`
3. **Description** 可填：`场景一设备维修助手智能体`（可不填）
4. 可见性选 **Public**（推荐）：
   - 教学模拟数据，无敏感信息；
   - Public 仓库才能直接用 zip 下载地址，不用在 Manifest 里配凭据。
5. **不要勾选**下面三项（本地已有文件，勾了会冲突）：
   - Add a README file
   - Add .gitignore
   - Choose a license
6. 点 **Create repository**。
7. 创建后页面会显示仓库地址，形如：
   ```
   https://github.com/你的用户名/scenario1-maintenance-agent.git
   ```
   复制这个地址，下一段要用。

---

## 第二段：在终端关联并推送

在你自己的终端（不是这里）执行以下命令，逐条复制：

```bash
cd D:/MyVision/First_Agent
git remote add origin 粘贴你复制的仓库地址
git branch -M main
git push -u origin main
```

第 3 条 `git push` 会弹出浏览器窗口让你登录 GitHub：

- 如果已登录，点 **Authorize** 即可。
- 如果未登录，先登录你的 GitHub 账号再授权。
- Git 凭据管理器会记住登录状态，以后不用重复登录。

推送成功后，终端会显示类似：

```
Writing objects: 100% (43/43), done.
To https://github.com/你的用户名/scenario1-maintenance-agent.git
 * [new branch]      main -> main
```

**验证**：刷新 GitHub 仓库页面，应该能看到 `agent/`、`data/`、`platform/`、`deploy/` 等目录。

---

## 第三段：把地址回填到 Manifest

用你自己的用户名替换 `你的用户名`，得到 zip 下载地址：

```
https://github.com/你的用户名/scenario1-maintenance-agent/archive/refs/heads/main.zip
```

这个文件地址可以直接在浏览器打开验证——会下载一个 zip。

打开 `deploy/manifest.example.json`，把这一行：

```json
"downloadUrl": "https://your-domain.example.com/scenario1_maintenance_agent.zip"
```

改成：

```json
"downloadUrl": "https://github.com/你的用户名/scenario1-maintenance-agent/archive/refs/heads/main.zip"
```

也可以用 Git 仓库方式（不用 downloadUrl）：

```json
{
  "name": "scenario1",
  "repository": "https://github.com/你的用户名/scenario1-maintenance-agent.git",
  "ref": "main",
  "initShellCommand": "cd /workspace/scenario1 && python generate_data.py"
}
```

两种二选一即可。推荐第一种（downloadUrl），沙箱直接下载 zip，不依赖 Git 凭据。

---

## 第四段：回到企业后台继续

拿到 downloadUrl 并回填 Manifest 后，接着做上云手册的**步骤 2～8**：

1. 新建 Agent，粘贴 `agent/system_prompt.md` 全文
2. 配 MCP：`/workspace/scenario1/platform/mcp_server.py`
3. Manifest 里粘贴修改后的 `deploy/manifest.example.json`
4. 发布 → Test Run
5. 验证通过后，接入 → API 集成

完整步骤见同目录的 `WorkBuddy企业智能体上云手册.md`。

---

## 常见问题

| 现象 | 处理 |
| --- | --- |
| push 时要求输入用户名密码 | GitHub 已禁用密码推送。用户名字段填你的 GitHub 用户名，密码字段填 Personal Access Token（PAT）。若 credential manager 弹浏览器，直接走浏览器登录更省事 |
| 浏览器授权后仍失败 | 在终端执行 `git config --get credential.helper` 应返回 `manager`；若不是，执行 `git config --global credential.helper manager` |
| zip 地址打不开 | 确认仓库是 Public；Private 仓库的 archive 链接需要 token，不能用裸地址 |
| 提示 remote already exists | 说明之前加过，执行 `git remote set-url origin 新地址` 覆盖 |
| 推送后 GitHub 看不到 data/ | 确认第一次提交包含全部 43 个文件；执行 `git ls-files | wc -l` 应为 43 |
