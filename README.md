# linkease-bins

本仓库是服务器六个 LinkEase 软件源目录的**文件镜像**。仓库中的 `repo/`、`repo-apk/` 路径与 `/home/openwrt-store/` 下的公开路径一一对应，保存完整的 IPK/APK、索引、签名和 `SHA256SUMS`。这里没有按版本划分的 `releases/` 目录。白名单仍由相邻 `istore-repo/repo/linkease-bins/contract.json` 管理。

| Git 目录 | 服务器公开目录 |
| --- | --- |
| `repo/x86_64/linkease-bin/` | `/home/openwrt-store/repo/x86_64/linkease-bin/` |
| `repo/aarch64_cortex-a53/linkease-bin/` | `/home/openwrt-store/repo/aarch64_cortex-a53/linkease-bin/` |
| `repo/all/linkease-noarch/` | `/home/openwrt-store/repo/all/linkease-noarch/` |
| `repo-apk/x86_64/linkease-bin/` | `/home/openwrt-store/repo-apk/x86_64/linkease-bin/` |
| `repo-apk/aarch64_generic/linkease-bin/` | `/home/openwrt-store/repo-apk/aarch64_generic/linkease-bin/` |
| `repo-apk/all/linkease-noarch/` | `/home/openwrt-store/repo-apk/all/linkease-noarch/` |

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

`check` 校验六个目录的文件清单、SHA-256、IPK/APK 索引和签名，以及 `istore-repo` 中的白名单。实际 `sync` 要求干净的 `main` 与 `origin/main` 相同。脚本只对六个固定的目标目录运行 `rsync --delete`，先同步到以 Git 提交哈希命名的服务器版本目录，核对后切换六个公开软链接。旧版本目录不被本脚本删除。公开目录的内容与 Git 对应目录一致；服务器上其他目录不在删除范围内。

编译新包后，先用现有 `linkease-bins/bin/publish.py prepare` 生成完整且已签名的软件源，再将其六个 feed 目录覆盖到本仓库相应路径，执行 `check`。只改包文件而不更新签名索引会被拒绝。其他软件包仍按 `istore-repo` Actions 发布；旧客户端使用的 `nas/nas_luci` 镜像仍按 `istore-repo` 的 PR 和 CI 流程更新。

如果服务器文件误删，可从 Git 恢复并运行 `sync`。若要回滚到旧内容，在 `main` 上创建一个恢复旧文件的提交、推送，然后运行 `sync`；已安装更高版本的设备不会因索引回滚自动降级。

服务器的完整版本目录建议至少保留 30 天，并保留当前和上一可用版本；本脚本不自动清理。签名私钥、SDK、构建缓存和暂存目录都不进入本仓库。
