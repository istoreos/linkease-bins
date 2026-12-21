# linkease-bins

这里保存**每次新编译的变化包**和构建来源。白名单以相邻 `istore-repo/repo/linkease-bins/contract.json` 为准。完整软件源、签名私钥、SDK 和历史快照继续放在相邻的 `linkease-bins/` 数据目录；不要将它们加入 Git。

服务器检出路径：`/mnt/sata1-1/istoreos-build/linkease-bins-git`。数据目录：`/mnt/sata1-1/istoreos-build/linkease-bins`。本仓库的 `releases/<ID>/` 只放本次变化的 IPK/APK、两个平台的 `source.lock.json` 和 `release.json`，不重复提交 140 个包组成的完整快照。

## 新版本的人工流程

1. 在 `openwrt-sdk-builder` 编译两种格式并确认构建成功、产物 SHA-256 与来源锁。将需要发布的包复制到 `releases/<ID>/ipk/<架构>/`、`releases/<ID>/apk/<架构>/`；保存构建机的 `source.lock.json`，填写 `release.json` 中的前一版本、白名单哈希、包名、版本、大小和哈希。
2. 在本仓库服务器检出目录运行 `python3 scripts/release.py check <ID>`。它核对文件、构建锁、白名单及包内元数据。随后运行 `python3 scripts/release.py stage <ID>`，将包按不可变 ID 放入相邻数据目录的 `staging/`。重复运行 `stage` 仅接受逐字节相同的文件。
3. 人工审查并提交、推送本仓库的 `main`。在服务器上确认工作区干净且 `main` 与 `origin/main` 相同，再运行 `python3 scripts/release.py publish <ID>`。此命令确认六个公开直达源仍指向 `previous_release_id`，调用现有发布器生成六份完整索引并签名、上传、切换软链接，最后核对公开地址。已激活的同一版本只做验证。
4. 按 `istore-repo/repo/linkease-bins/README.md` 将同一快照镜像到旧 `nas/nas_luci`，通过 PR 合入并等待原有 `ci.yml` 成功。之后运行 `python3 scripts/release.py verify <ID> --legacy`，确认新旧源的版本与文件哈希一致。旧客户端兼容仍依赖这一步。

已有的 `linkeasefull-r4-20261220-01` 是首份记录：它已在公开源发布。本仓库提交它用于固定构建来源和包哈希；运行 `check` 或 `verify` 即可，不需要重新发布。

## 回滚与保留

发布器当前保留了 `initial-20261220` 和 `linkeasefull-r4-20261220-01` 两个不可变公开版本。直达源可在数据目录使用 `python3 bin/publish.py activate --release-id <已验证的旧版本>` 切换；旧源还需要通过 `istore-repo` 的回退 PR 和 CI 恢复。已安装更高版本的客户端需要更高版本的修复包才能自动升级，切换索引不会自动降级设备。

Git 提交和版本 tag 可以长期保留。服务器上的完整快照至少保留 30 天，并始终保留当前版和上一已验证版。当前没有自动删除脚本，清理前必须核对六个公开软链接及回滚记录。

当前最大白名单包约 49.5 MB。若后续单文件超过 GitHub 普通 Git 的限制，先配置 Git LFS；服务器当前没有安装 Git LFS。不要将 `.keys/`、`.tools/`、`staging/`、`snapshots/` 或 `legacy-mirror/` 放进本仓库。
