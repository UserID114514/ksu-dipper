# BakaSU kernel for Xiaomi Mi 8 (dipper)

小米 8（`dipper`，SDM845，Android 10 / Linux 4.9.186）的 BakaSU 内核构建，附 SUSFS 4.9 移植的完整备份。

## 结论速查

| 需求 | 走哪条 |
|---|---|
| 能 root、不含隐藏 | `nosusfs`（manual hook） |
| 要藏 root 过检测 | `susfs`（SUSFS v2.4.0 inline hook） |

**LKM 模式不可用**：4.9 非 GKI，没有 KMI，`CONFIG_KSU=m` 这条路报废。

## 两个 hook 模式

`Kconfig` 里三选一（`choice`）：`KSU_TRACEPOINT_HOOK` / `KSU_MANUAL_HOOK` / `KSU_SUSFS`。

- **Tracepoint** 只支持 GKI 2.0（5.10+），Kbuild 会硬拦 Non-GKI
- **Manual Hook** 要改内核源码插入 `ksu_handle_*`
- **SUSFS Inline** 用 SUSFS 自带的内联 hook，内核侧必须先移植 `fs/susfs.c`

## 目录

```
.github/workflows/build-dipper.yml   gcc-11 路线（历史，止步于手动 hook 校验）
.github/workflows/build-dipper-gcc49.yml  AOSP GCC 4.9 路线
ak3-dipper/          AnyKernel3 模板（device.name1=dipper）
mkkzip.sh            把 Image.gz-dtb 打成卡刷包
patch_manual_hook.py 4 处 manual hook 插桩（AUTO 模式）
susfs-4.9/           ★ SUSFS v2.4.0 移植的完整备份（补丁 + 集成脚本）
```

## SUSFS v2.4.0 移植的要点

`susfs-4.9/` 里是可用的一套：

| 文件 | 作用 |
|---|---|
| `patches/susfs_patch_to_4.9.patch` | SUSFS **v2.4.0** 的非 GKI 4.9 内核侧补丁（21 个文件） |
| `patches/susfs_inline_hook_bakasu.sh` | 适配 BakaSU 的 inline hook 注入器（7 处） |
| `patches/dipper-4.9-manual-hook.patch` | manual hook 的参考 diff |
| `scripts/integrate_susfs.sh` | 一键集成：补丁 → fixup → 接线 → 注入 → 校验 |
| `scripts/fixup_4.9_*.py` | 4.9 特有的三处 fixup（无 statx、inotify_mark_user_mask、inline hook 签名） |

### 为什么必须 2.4.0 而不是 2.3.0

最新的 BakaSU 管理器已经在调用 SUSFS 2.4.0 才有的命令：

```
supercall/dispatch.c:1121: error: 'CMD_SUSFS_SET_SUS_PATH_UID_FILTER' undeclared
supercall/dispatch.c:1177: error: 'CMD_SUSFS_SET_PRIORITY_UID_FILTER' undeclared
```

2.3.0 补丁里这两个宏 **0 处**，2.4.0 才有：

```c
#define CMD_SUSFS_SET_SUS_PATH_UID_FILTER 0x55554
#define CMD_SUSFS_SET_PRIORITY_UID_FILTER 0x60030
```

### 上游版本现状（2026-11）

| 分支 | SUSFS 版本 |
|---|---|
| `gki-android12-5.10` 及以后的 GKI 分支 | **v2.4.0**（活跃） |
| `kernel-4.9` / `4.14` / `4.19` / `5.4` | v1.5.5（2025-02 起冻结） |

上游已放弃非 GKI。4.9 能跑 2.4.0 靠的是社区的移植
（`JackA1ltman/NonGKI_Kernel_Build_2nd`）。

## 编译要点

- **工具链**：AOSP GCC 4.9（Android 10 原配），别用 clang —— 4.9 的 Makefile 对 clang 的
  `GCC_TOOLCHAIN` 探测失败时会退化成 `--gcc-toolchain=.`，导致所有 cc-option 测试失败
- **小米的 `gcc-wrapper.py`**：`Makefile:364` 把编译器包了一层 python2 脚本，警告即错误，
  必须替换成 passthrough 或用命令行 `CC=` 覆盖
- **dtc 的 `yylloc`**：gcc 10+ 的 `-fno-common` 会撞上重复定义，改成 `extern`
- **`AUTO_*` 三个选项**：4.9 ≥ 4.3 会走 `DEFINE_STATIC_KEY_TRUE`，类型是
  `struct static_key_true`，与手工注入的 `extern bool` 冲突，必须关掉

## 刷入

1. 备份 boot：`dd if=/dev/block/bootdevice/by-name/boot of=/sdcard/boot-backup.img`
2. 刷 zip（TWRP / KernelFlasher）
3. 卡开机：`fastboot --disable-verity --disable-verification flash vbmeta vbmeta.img`
4. 先 nosusfs 验证 root，再换 susfs

## 注意

本仓库不含任何密钥。推送用的 token 请勿写进文件或提交历史。
