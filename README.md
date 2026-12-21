# linkease-bins

本仓库是服务器六个 LinkEase 软件源目录的**文件镜像**。仓库中的 `repo/`、`repo-apk/` 路径与 `/home/openwrt-store/` 下的公开路径一一对应，保存完整的 IPK/APK、索引、签名和 `SHA256SUMS`。这里没有按版本划分的 `releases/` 目录。白名单的源码仍在 GitHub `istoreos/istore-repo` 的 `repo/linkease-bins/contract.json`；本机使用相邻 `linkease-bins/bin/contract.json` 部署副本校验包。

| Git 目录 | 服务器公开目录 |
| --- | --- |
| `repo/x86_64/linkease-bin/` | `/home/openwrt-store/repo/x86_64/linkease-bin/` |
| `repo/aarch64_cortex-a53/linkease-bin/` | `/home/openwrt-store/repo/aarch64_cortex-a53/linkease-bin/` |
| `repo/all/linkease-noarch/` | `/home/openwrt-store/repo/all/linkease-noarch/` |
| `repo-apk/x86_64/linkease-bin/` | `/home/openwrt-store/repo-apk/x86_64/linkease-bin/` |
| `repo-apk/aarch64_generic/linkease-bin/` | `/home/openwrt-store/repo-apk/aarch64_generic/linkease-bin/` |
| `repo-apk/all/linkease-noarch/` | `/home/openwrt-store/repo-apk/all/linkease-noarch/` |

当前镜像覆盖白名单的 17 个插件类别。契约中的 `dsh-native`、`dsh-docker`、`quickstart-netpolicy` 尚未发布；`istore-repo/repo/linkease-bins/README.md` 将其列为 `not_yet_published`，不是同步遗漏。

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

`check` 校验六个目录的文件清单、SHA-256、IPK/APK 索引和签名，以及已部署的白名单副本。实际 `sync` 要求干净的 `main` 与 `origin/main` 相同。脚本只对六个固定的目标目录运行 `rsync --delete`，先同步到以 Git 提交哈希命名的服务器版本目录，核对后切换六个公开软链接。旧版本目录不被本脚本删除。公开目录的内容与 Git 对应目录一致；服务器上其他目录不在删除范围内。

`openwrt-sdk-builder` 的 `build-git` 把两种格式的包放到相邻 `linkease-bins/staging/<BUILD_ID>/`，**不会直接改动此 Git 仓库**。两个平台编译完成后，在本仓库目录运行：

```bash
python3 scripts/import_build.py <arm64-BUILD_ID> <x64-BUILD_ID>
python3 scripts/import_build.py <arm64-BUILD_ID> <x64-BUILD_ID> --apply
python3 scripts/sync.py check
```

第一条只预览文件变化；`--apply` 才把包、重新签名的索引写入六个 Git 目录。未变化的目录保留原索引，随后人工检查、提交和推送，再执行 `sync --dry-run` 与 `sync`。也可以只导入一个平台的 Build ID；另一平台的现有包会保留。其他软件包仍按 `istore-repo` Actions 发布；旧客户端使用的 `nas/nas_luci` 镜像仍按 `istore-repo` 的 PR 和 CI 流程更新。
首次导入有文件变化时，先将本脚本和 README 的改动提交；`--apply` 写入变更前要求 Git 工作区干净。产物与 Git 完全一致时，`--apply` 安全地结束，不修改工作区。

如果服务器文件误删，可从 Git 恢复并运行 `sync`。若要回滚到旧内容，在 `main` 上创建一个恢复旧文件的提交、推送，然后运行 `sync`；已安装更高版本的设备不会因索引回滚自动降级。

服务器的完整版本目录建议至少保留 30 天，并保留当前和上一可用版本；本脚本不自动清理。签名私钥、SDK、构建缓存和暂存目录都不进入本仓库。
