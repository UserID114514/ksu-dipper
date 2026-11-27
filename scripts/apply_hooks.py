#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
为 ReSukiSU Non-GKI (CONFIG_KSU_MANUAL_HOOK) 注入内核钩子。

目标内核: Xiaomi dipper-q-oss / sdm845 / Linux 4.9.186

用法:
    python3 apply_hooks.py /path/to/kernel/source

设计要点
--------
* 不依赖任何硬编码行号。官方文档 manual-integrate 里给的 @@ 行号对本源码树
  偏差在 0~260 行之间，execve 那节引用的 __do_execve_file 在本树根本不存在。
* 用「函数签名 -> 函数体内标志串」两级定位，抗上下文漂移。
* 幂等：重复执行不会重复插入。
* 任一钩子定位失败立即非零退出 —— 宁可不产出，也不要产出一个「看起来成功
  但根本没钩上」的镜像（那会刷进去没有 root 的内核）。
"""

import os
import sys

GUARD = "CONFIG_KSU_MANUAL_HOOK"

# 同一函数内，标志串距离函数签名超过该长度就认为定位失败（找错函数了）
MAX_ANCHOR_SPAN = 2000


class HookError(Exception):
    pass


def _read(path):
    with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
        return f.read()


def _write(path, text):
    with open(path, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(text)


def inject(src, func_marker, inner_marker, payload, label, before=False):
    """在 func_marker 之后首次出现的 inner_marker 处插入 payload。

    before=False -> 插在 inner_marker 之后
    before=True  -> 插在 inner_marker 之前

    幂等检查必须限定在该函数作用域内：newfstatat 与 fstatat64 要插入的调用
    字符串完全相同，用全局搜索会把后者的缺失误判成「已存在」而静默跳过。
    """
    fi = src.find(func_marker)
    if fi < 0:
        raise HookError("找不到函数锚点 -> %s" % label)

    ii = src.find(inner_marker, fi)
    if ii < 0:
        raise HookError("函数内找不到插入点 [%s] -> %s"
                        % (inner_marker.strip()[:48].replace("\n", "\\n"), label))
    if ii - fi > MAX_ANCHOR_SPAN:
        raise HookError("插入点距离函数签名 %d 字符，怀疑定位到了别的函数 -> %s"
                        % (ii - fi, label))

    # 幂等窗口：before=True 时 payload 落在函数签名之前，窗口必须向前开，
    # 否则第二次运行扫不到已插入的 extern 块，会重复插入。
    if before:
        scope_start = max(0, fi - len(payload) - 256)
        scope_end = ii + len(inner_marker) + 64
    else:
        scope_start = fi
        scope_end = ii + len(inner_marker) + len(payload) + 64

    if payload.strip() and payload.strip() in src[scope_start:scope_end]:
        print("       = 已存在，跳过 (%s)" % label)
        return src, False

    if before:
        print("       + 注入 (%s)" % label)
        return src[:ii] + payload + src[ii:], True

    end = ii + len(inner_marker)
    print("       + 注入 (%s)" % label)
    return src[:end] + payload + src[end:], True


def guard(payload_body):
    return "#ifdef %s\n%s#endif\n" % (GUARD, payload_body)


# ---------------------------------------------------------------------------
# 各文件的钩子定义
# ---------------------------------------------------------------------------

def patch_stat(root):
    """fs/stat.c —— 4 处插入：newfstatat / fstatat64 / newfstat / fstat64"""
    path = os.path.join(root, "fs/stat.c")
    src = _read(path)

    extern_block = guard(
        "__attribute__((hot))\n"
        "extern int ksu_handle_stat(int *dfd, const char __user **filename_user,\n"
        "\t\t\t\tint *flags);\n"
        "\n"
        "extern void ksu_handle_newfstat_ret(unsigned int *fd, struct stat __user **statbuf_ptr);\n"
        "#if defined(__ARCH_WANT_STAT64) || defined(__ARCH_WANT_COMPAT_STAT64)\n"
        "extern void ksu_handle_fstat64_ret(unsigned long *fd, struct stat64 __user **statbuf_ptr);\n"
        "#endif\n") + "\n"

    src, _ = inject(src,
                    "#if !defined(__ARCH_WANT_STAT64) || defined(__ARCH_WANT_SYS_NEWFSTATAT)",
                    "#if !defined(__ARCH_WANT_STAT64) || defined(__ARCH_WANT_SYS_NEWFSTATAT)",
                    extern_block, "stat.c 外部声明块", before=True)

    # newfstatat —— 取入参（dfd/filename/flag）
    src, _ = inject(src,
                    "SYSCALL_DEFINE4(newfstatat, int, dfd, const char __user *, filename,",
                    "\tint error;\n",
                    guard("\tksu_handle_stat(&dfd, &filename, &flag);\n") + "\n",
                    "newfstatat 入参钩子")

    # fstatat64 —— 同上，供 32 位 su 使用
    src, _ = inject(src,
                    "SYSCALL_DEFINE4(fstatat64, int, dfd, const char __user *, filename,",
                    "\tint error;\n",
                    guard("\tksu_handle_stat(&dfd, &filename, &flag);\n") + "\n",
                    "fstatat64 入参钩子")

    # newfstat —— 取返回值
    src, _ = inject(src,
                    "SYSCALL_DEFINE2(newfstat, unsigned int, fd, struct stat __user *, statbuf)",
                    "\t\terror = cp_new_stat(&stat, statbuf);\n",
                    "\n" + guard("\tksu_handle_newfstat_ret(&fd, &statbuf);\n"),
                    "newfstat 返回值钩子")

    # fstat64 —— 同上，供 32 位 su 使用
    src, _ = inject(src,
                    "SYSCALL_DEFINE2(fstat64, unsigned long, fd, struct stat64 __user *, statbuf)",
                    "\t\terror = cp_new_stat64(&stat, statbuf);\n",
                    "\n" + guard("\tksu_handle_fstat64_ret(&fd, &statbuf);\n"),
                    "fstat64 返回值钩子")

    _write(path, src)


def patch_exec(root):
    """fs/exec.c —— do_execveat_common（3.14+ 路径，走 ksu_handle_execveat）"""
    path = os.path.join(root, "fs/exec.c")
    src = _read(path)

    extern_block = guard(
        "__attribute__((hot))\n"
        "extern int ksu_handle_execveat(int *fd, struct filename **filename_ptr,\n"
        "\t\t\t\tvoid *argv, void *envp, int *flags);\n") + "\n"

    func_marker = "static int do_execveat_common(int fd, struct filename *filename,"

    src, _ = inject(src, func_marker, func_marker, extern_block,
                    "exec.c 外部声明块", before=True)

    src, _ = inject(src, func_marker,
                    "\tchar *pathbuf = NULL;\n",
                    guard("\tksu_handle_execveat(&fd, &filename, &argv, &envp, &flags);\n") + "\n",
                    "do_execveat_common 钩子", before=True)

    _write(path, src)


def patch_open(root):
    """fs/open.c —— SYSCALL faccessat（4.19- 布局）"""
    path = os.path.join(root, "fs/open.c")
    src = _read(path)

    func_marker = "SYSCALL_DEFINE3(faccessat, int, dfd, const char __user *, filename, int, mode)"

    extern_block = guard(
        "__attribute__((hot))\n"
        "extern int ksu_handle_faccessat(int *dfd, const char __user **filename_user,\n"
        "\t\t\t\tint *mode, int *flags);\n") + "\n"

    src, _ = inject(src, func_marker, func_marker, extern_block,
                    "open.c 外部声明块", before=True)

    src, _ = inject(src, func_marker,
                    "\tunsigned int lookup_flags = LOOKUP_FOLLOW;\n",
                    "\n" + guard("\tksu_handle_faccessat(&dfd, &filename, &mode, NULL);\n"),
                    "faccessat 钩子")

    _write(path, src)


def patch_reboot(root):
    """kernel/reboot.c —— SYSCALL reboot（3.11+ 布局）"""
    path = os.path.join(root, "kernel/reboot.c")
    src = _read(path)

    func_marker = "SYSCALL_DEFINE4(reboot, int, magic1, int, magic2, unsigned int, cmd,"

    extern_block = guard(
        "extern int ksu_handle_sys_reboot(int magic1, int magic2, unsigned int cmd, "
        "void __user **arg);\n") + "\n"

    src, _ = inject(src, func_marker, func_marker, extern_block,
                    "reboot.c 外部声明块", before=True)

    src, _ = inject(src, func_marker,
                    "\tint ret = 0;\n",
                    guard("\tksu_handle_sys_reboot(magic1, magic2, cmd, &arg);\n") + "\n",
                    "sys_reboot 钩子")

    _write(path, src)


def patch_sys(root):
    """kernel/sys.c —— SYSCALL setresuid（4.17- 布局，4.9 走这条）"""
    path = os.path.join(root, "kernel/sys.c")
    src = _read(path)

    func_marker = "SYSCALL_DEFINE3(setresuid, uid_t, ruid, uid_t, euid, uid_t, suid)"

    extern_block = guard(
        "extern int ksu_handle_setresuid(uid_t ruid, uid_t euid, uid_t suid);\n") + "\n"

    src, _ = inject(src, func_marker, func_marker, extern_block,
                    "sys.c 外部声明块", before=True)

    src, _ = inject(src, func_marker,
                    "\tkuid_t kruid, keuid, ksuid;\n",
                    "\n" + guard("\t(void)ksu_handle_setresuid(ruid, euid, suid);\n"),
                    "setresuid 钩子")

    _write(path, src)


def patch_input(root):
    """drivers/input/input.c —— input_event"""
    path = os.path.join(root, "drivers/input/input.c")
    src = _read(path)

    func_marker = "void input_event(struct input_dev *dev,"

    extern_block = guard(
        "extern bool ksu_input_hook __read_mostly;\n"
        "extern __attribute__((cold)) int ksu_handle_input_handle_event(\n"
        "\t\t\tunsigned int *type, unsigned int *code, int *value);\n") + "\n"

    src, _ = inject(src, func_marker, func_marker, extern_block,
                    "input.c 外部声明块", before=True)

    src, _ = inject(src, func_marker,
                    "\tunsigned long flags;\n",
                    "\n" + guard("\tif (unlikely(ksu_input_hook))\n"
                                 "\t\tksu_handle_input_handle_event(&type, &code, &value);\n"),
                    "input_event 钩子")

    _write(path, src)


def patch_read_write(root):
    """fs/read_write.c —— SYSCALL read（4.19- 布局）"""
    path = os.path.join(root, "fs/read_write.c")
    src = _read(path)

    func_marker = "SYSCALL_DEFINE3(read, unsigned int, fd, char __user *, buf, size_t, count)"

    extern_block = guard(
        "extern bool ksu_init_rc_hook __read_mostly;\n"
        "extern __attribute__((cold)) int ksu_handle_sys_read(unsigned int fd,\n"
        "\t\t\t\tchar __user **buf_ptr, size_t *count_ptr);\n") + "\n"

    src, _ = inject(src, func_marker, func_marker, extern_block,
                    "read_write.c 外部声明块", before=True)

    src, _ = inject(src, func_marker,
                    "\tssize_t ret = -EBADF;\n",
                    "\n" + guard("\tif (unlikely(ksu_init_rc_hook))\n"
                                 "\t\tksu_handle_sys_read(fd, &buf, &count);\n"),
                    "sys_read 钩子")

    _write(path, src)


PATCHERS = [
    ("fs/stat.c",                 patch_stat),
    ("fs/exec.c",                 patch_exec),
    ("fs/open.c",                 patch_open),
    ("kernel/reboot.c",           patch_reboot),
    ("kernel/sys.c",              patch_sys),
    ("drivers/input/input.c",     patch_input),
    ("fs/read_write.c",           patch_read_write),
]


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        return 2

    root = os.path.abspath(sys.argv[1])
    if not os.path.isdir(os.path.join(root, "fs")):
        print("[ERROR] %s 看起来不是内核源码根目录" % root)
        return 2

    print("== 注入 ReSukiSU manual hooks 到 %s ==" % root)

    failed = []
    for rel, fn in PATCHERS:
        print("  [*] %s" % rel)
        try:
            fn(root)
        except HookError as e:
            print("       ! %s" % e)
            failed.append(rel)
        except FileNotFoundError:
            print("       ! 文件不存在")
            failed.append(rel)

    if failed:
        print("\n[ERROR] 以下文件钩子注入失败: %s" % ", ".join(failed))
        print("[ERROR] 拒绝继续 —— 缺少钩子会编出没有 root 的内核。")
        return 1

    print("\n[OK] 全部 %d 个文件的钩子注入完成。" % len(PATCHERS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
