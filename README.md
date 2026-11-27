# BakaSU kernel + AnyKernel3 for Xiaomi Mi 8 (dipper)

小米 8（`dipper`，SDM845，Android 10 / 内核 4.9.186）的 BakaSU 内核构建。

## 为什么不能用 LKM

`dipper-q-oss` 是 Linux 4.9，非 GKI，没有 KMI。BakaSU 的 LKM 模式（`CONFIG_KSU=m`）
只支持 GKI 2.0（5.10+），所以这里只能把 KernelSU 编进内核本体，并使用 Manual Hook。

关键配置（`dipper_user_defconfig` 里缺 `KPROBES`，必须补）：

```
CONFIG_KSU=y
CONFIG_KPROBES=y
CONFIG_KSU_MANUAL_HOOK=y
CONFIG_KSU_MANUAL_HOOK_AUTO_SETUID_HOOK=y
CONFIG_KSU_MANUAL_HOOK_AUTO_INITRC_HOOK=y
CONFIG_KSU_MULTI_MANAGER_SUPPORT=y
```

## 用 GitHub Actions 编译

1. 新建仓库（public 免额度），把本目录推上去
2. Actions → **Build BakaSU kernel for dipper** → Run workflow
3. 跑完在 artifact `bakasu-dipper` 里拿 `BakaSU-dipper-*.zip` 和 `Image.gz-dtb`

约 40–70 分钟。工作流用 `ubuntu-22.04` + `clang-14`（跑在 apt 里，不用下 AOSP 工具链）。

## 本地打包（已经编好内核的情况下）

```bash
sh mkkzip.sh out/arch/arm64/boot/Image.gz-dtb
```

## 刷入

卡刷 `BakaSU-dipper-*.zip`。AnyKernel3 已配好 dipper 参数：

- `BLOCK=/dev/block/bootdevice/by-name/boot`，`IS_SLOT_DEVICE=0`（A-only）
- `device.name1=dipper`，刷错机型会拒绝
- `PATCH_VBMETA_FLAG=auto`，自动处理 AVB

**刷之前务必先备份 boot 分区**，并且底包版本要和现在系统一致。

## 注意

本仓库不含任何密钥。推送用的 token 请勿写进文件或提交历史。
