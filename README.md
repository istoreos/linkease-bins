# linkease-bins

本仓库是服务器六个 LinkEase 软件源目录的**文件镜像**。仓库中的 `repo/`、`repo-apk/` 路径与 `/home/openwrt-store/` 下的公开路径一一对应，保存完整的 IPK/APK、索引、签名和 `SHA256SUMS`。这里没有按版本划分的 `releases/` 目录。白名单原件是本仓库的 `contract.json`；构建机使用相邻 `linkease-bins/bin/contract.json` 部署副本，`check` 会核对两者一致。

| Git 目录 | 服务器公开目录 |
| --- | --- |
| `repo/x86_64/linkease-bin/` | `/home/openwrt-store/repo/x86_64/linkease-bin/` |
| `repo/aarch64_cortex-a53/linkease-bin/` | `/home/openwrt-store/repo/aarch64_cortex-a53/linkease-bin/` |
| `repo/all/linkease-noarch/` | `/home/openwrt-store/repo/all/linkease-noarch/` |
| `repo-apk/x86_64/linkease-bin/` | `/home/openwrt-store/repo-apk/x86_64/linkease-bin/` |
| `repo-apk/aarch64_generic/linkease-bin/` | `/home/openwrt-store/repo-apk/aarch64_generic/linkease-bin/` |
| `repo-apk/all/linkease-noarch/` | `/home/openwrt-store/repo-apk/all/linkease-noarch/` |

当前白名单覆盖 28 个插件类别、64 个包名；`dsh-docker` 尚未导入；`quickstart-netpolicy` 已按独立包导入本仓库。公网源内容以最近一次同步结果为准。调整白名单时，先修改并提交本仓库的 `contract.json`，再将同一文件部署到相邻的 `linkease-bins/bin/contract.json`，然后编译新包。

## 人工同步

在 `192.168.9.54:2222` 的 `/mnt/sata1-1/istoreos-build/linkease-bins-git` 中：

```bash
python3 scripts/sync.py check
git add -A
git diff --cached --stat
git diff --cached --check
git commit -m 'Update LinkEase feeds'
git push -u origin main
python3 scripts/sync.py sync --dry-run
python3 scripts/sync.py sync
```

首次导入的文件已经与当前公开源一致。提交并推送首次目录镜像后，无需为相同内容执行实际 `sync`；从下一次文件变更开始按以上流程同步。

`check` 校验六个目录的文件清单、SHA-256、IPK 索引签名、APK 文件和索引签名，以及已部署的白名单副本。实际 `sync` 要求干净的 `main` 与 `origin/main` 相同。脚本只对六个固定的目标目录运行 `rsync --delete`，先同步到以 Git 提交哈希命名的服务器版本目录，核对后切换六个公开软链接，最后删除这些源目录下未被引用的旧版本目录。公开目录的内容与 Git 对应目录一致；服务器上其他目录不在删除范围内。

旧 APK 文件如仍由 SDK 临时密钥签署，可在干净的 `main` 上预览 `python3 scripts/resign_apks.py`，再执行 `python3 scripts/resign_apks.py --apply`。该操作使用发布密钥重新签署 APK、重建索引和校验和，之后需要提交、推送并人工同步。

`openwrt-sdk-builder` 的 `build-git` 把两种格式的包放到相邻 `linkease-bins/staging/<BUILD_ID>/`，**不会直接改动此 Git 仓库**。两个平台编译完成后，在本仓库目录运行：

```bash
python3 scripts/import_build.py <arm64-BUILD_ID> <x64-BUILD_ID>
python3 scripts/import_build.py <arm64-BUILD_ID> <x64-BUILD_ID> --apply
python3 scripts/sync.py check
```

第一条只预览文件变化；`--apply` 使用发布密钥重新签署新 APK 文件、生成签名索引，再写入六个 Git 目录。未变化的目录保留原索引，随后人工检查、提交和推送，再执行 `sync --dry-run` 与 `sync`。也可以只导入一个平台的 Build ID；另一平台的现有包会保留。其他软件包仍按 `istore-repo` Actions 发布；白名单包只从本仓库的六个直达源提供。`istore-repo` 的 `isfeeds.conf` 已列出直达源。
首次导入有文件变化时，先将本脚本和 README 的改动提交；`--apply` 写入变更前要求 Git 工作区干净。产物与 Git 完全一致时，`--apply` 安全地结束，不修改工作区。

如果服务器文件误删，可从 Git 恢复并运行 `sync`。若要回滚到旧内容，在 `main` 上创建一个恢复旧文件的提交、推送，然后运行 `sync`；已安装更高版本的设备不会因索引回滚自动降级。

服务器的六个直达源仅保留当前版本目录；需要回滚时从 Git 恢复并重新同步。签名私钥、SDK、构建缓存和暂存目录都不进入本仓库。

## Quickstart NetPolicy 独立更新

`quickstart-netpolicy` 使用自己的版本号，可以只导入该包，无需同时更新
`quickstart` 或 `luci-app-quickstart`。白名单中的插件分类不构成整组发布约束。
后续独立构建任务仅选择 `packages: ["quickstart-netpolicy"]`，并在每次发布时
确认源码分支、版本、两种架构与两种格式的验收证据。

本次导入 IPK `0.2.1-rc20261113-1`、APK `0.2.1_rc20261113-r1`，
包含 x86_64、ARM64 共四个包。它们提取自已验收的
`quickstart-0.19.4-x64-20261231T035600Z` 和
`quickstart-0.19.4-arm64-20261231T035600Z`，本次未重新编译或修改版本。
新 APK 已重新使用生产发布密钥签署；Quickstart、LuCI 及其他包保持不变。
