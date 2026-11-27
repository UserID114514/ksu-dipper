#!/usr/bin/env python3
"""给 dipper 的 4.9 内核插入 BakaSU Manual Hook 所需的 hook。

参考 https://bakasu.org/guide/manual-integrate.html 的 4.9 分支写法：
  fs/exec.c      do_execveat_common        -> ksu_handle_execveat / _post_execveat
  fs/open.c      SYSCALL_DEFINE3(faccessat)-> ksu_handle_faccessat
  fs/stat.c      newfstatat / newfstat / fstat64
  kernel/reboot.c SYSCALL_DEFINE4(reboot)  -> ksu_handle_sys_reboot

setuid / init_rc / input 走 AUTO_* 的 LSM 与 input_handler 自动 hook，无需手工插桩。
"""
import sys

ROOT = sys.argv[1] if len(sys.argv) > 1 else "ksrc"
HITS = []


def edit(path, old, new, label):
    full = f"{ROOT}/{path}"
    with open(full, encoding="utf-8") as f:
        s = f.read()
    n = s.count(old)
    if n != 1:
        raise SystemExit(f"[!] {path}: 锚点 {label} 命中 {n} 次（应为 1）\n--- 锚点 ---\n{old}")
    with open(full, "w", encoding="utf-8") as f:
        f.write(s.replace(old, new))
    HITS.append(f"{path}: {label}")


def insert_before_return(path, marker, code, label):
    """在函数 marker 内第一个 '\n\treturn error;\n}' 之前插入 code"""
    full = f"{ROOT}/{path}"
    with open(full, encoding="utf-8") as f:
        s = f.read()
    i = s.find(marker)
    if i < 0:
        raise SystemExit(f"[!] {path}: 找不到函数 {marker}")
    j = s.find("\n\treturn error;\n}", i)
    if j < 0:
        raise SystemExit(f"[!] {path}: 函数 {marker} 里没有 return error")
    s = s[:j] + "\n\n#ifdef CONFIG_KSU_MANUAL_HOOK\n" + code + "\n#endif" + s[j:]
    with open(full, "w", encoding="utf-8") as f:
        f.write(s)
    HITS.append(f"{path}: {label}")


# ---------------- fs/exec.c ----------------
edit(
    "fs/exec.c",
    "static int do_execveat_common(int fd, struct filename *filename,",
    """#ifdef CONFIG_KSU_MANUAL_HOOK
__attribute__((hot))
extern int ksu_handle_execveat(int *fd, struct filename **filename_ptr,
\t\t\t\tvoid *argv, void *envp, int *flags);
__attribute__((hot))
extern int ksu_handle_post_execveat(int *fd, struct filename **filename_ptr,
\t\t\t\tvoid *argv, void *envp, int *flags, int *retval);
#endif

static int do_execveat_common(int fd, struct filename *filename,""",
    "execveat 声明",
)

edit(
    "fs/exec.c",
    """\tstruct files_struct *displaced;
\tint retval;

\tif (IS_ERR(filename))""",
    """\tstruct files_struct *displaced;
\tint retval;

#ifdef CONFIG_KSU_MANUAL_HOOK
\tksu_handle_execveat(&fd, &filename, &argv, &envp, &flags);
#endif
\tif (IS_ERR(filename))""",
    "execveat 调用",
)

edit(
    "fs/exec.c",
    """out_ret:
\tputname(filename);
\treturn retval;""",
    """out_ret:

#ifdef CONFIG_KSU_MANUAL_HOOK
\tksu_handle_post_execveat(&fd, &filename, &argv, &envp, &flags, &retval);
#endif

\tputname(filename);
\treturn retval;""",
    "post_execveat 调用",
)

# ---------------- fs/open.c ----------------
edit(
    "fs/open.c",
    "SYSCALL_DEFINE3(faccessat, int, dfd, const char __user *, filename, int, mode)",
    """#ifdef CONFIG_KSU_MANUAL_HOOK
__attribute__((hot))
extern int ksu_handle_faccessat(int *dfd, const char __user **filename_user,
\t\t\t\tint *mode, int *flags);
#endif

SYSCALL_DEFINE3(faccessat, int, dfd, const char __user *, filename, int, mode)""",
    "faccessat 声明",
)

edit(
    "fs/open.c",
    """\tunsigned int lookup_flags = LOOKUP_FOLLOW;

\tif (mode & ~S_IRWXO)""",
    """\tunsigned int lookup_flags = LOOKUP_FOLLOW;

#ifdef CONFIG_KSU_MANUAL_HOOK
\tksu_handle_faccessat(&dfd, &filename, &mode, NULL);
#endif

\tif (mode & ~S_IRWXO)""",
    "faccessat 调用",
)

# ---------------- fs/stat.c ----------------
edit(
    "fs/stat.c",
    "SYSCALL_DEFINE4(newfstatat, int, dfd, const char __user *, filename,",
    """#ifdef CONFIG_KSU_MANUAL_HOOK
__attribute__((hot))
extern int ksu_handle_stat(int *dfd, const char __user **filename_user, int *flags);

extern void ksu_handle_newfstat_ret(unsigned int *fd, struct stat __user **statbuf_ptr);
#if defined(__ARCH_WANT_STAT64) || defined(__ARCH_WANT_COMPAT_STAT64)
extern void ksu_handle_fstat64_ret(unsigned long *fd, struct stat64 __user **statbuf_ptr);
#endif
#endif

SYSCALL_DEFINE4(newfstatat, int, dfd, const char __user *, filename,""",
    "stat 声明",
)

edit(
    "fs/stat.c",
    """SYSCALL_DEFINE4(newfstatat, int, dfd, const char __user *, filename,
\t\tstruct stat __user *, statbuf, int, flag)
{
\tstruct kstat stat;
\tint error;

\terror = vfs_fstatat(dfd, filename, &stat, flag);""",
    """SYSCALL_DEFINE4(newfstatat, int, dfd, const char __user *, filename,
\t\tstruct stat __user *, statbuf, int, flag)
{
\tstruct kstat stat;
\tint error;

#ifdef CONFIG_KSU_MANUAL_HOOK
\tksu_handle_stat(&dfd, &filename, &flag);
#endif
\terror = vfs_fstatat(dfd, filename, &stat, flag);""",
    "stat 调用",
)

insert_before_return(
    "fs/stat.c",
    "SYSCALL_DEFINE2(newfstat, unsigned int, fd, struct stat __user *, statbuf)",
    "\tksu_handle_newfstat_ret(&fd, &statbuf);",
    "newfstat 返回值 hook",
)

insert_before_return(
    "fs/stat.c",
    "SYSCALL_DEFINE2(fstat64, unsigned long, fd, struct stat64 __user *, statbuf)",
    "\tksu_handle_fstat64_ret(&fd, &statbuf);",
    "fstat64 返回值 hook",
)

# ---------------- kernel/reboot.c ----------------
edit(
    "kernel/reboot.c",
    "SYSCALL_DEFINE4(reboot, int, magic1, int, magic2, unsigned int, cmd,",
    """#ifdef CONFIG_KSU_MANUAL_HOOK
extern int ksu_handle_sys_reboot(int magic1, int magic2, unsigned int cmd,
\t\t\t\tvoid __user **arg);
#endif

SYSCALL_DEFINE4(reboot, int, magic1, int, magic2, unsigned int, cmd,""",
    "reboot 声明",
)

edit(
    "kernel/reboot.c",
    """\tchar buffer[256];
\tint ret = 0;

\t/* We only trust the superuser with rebooting the system. */""",
    """\tchar buffer[256];
\tint ret = 0;

#ifdef CONFIG_KSU_MANUAL_HOOK
\tksu_handle_sys_reboot(magic1, magic2, cmd, &arg);
#endif

\t/* We only trust the superuser with rebooting the system. */""",
    "reboot 调用",
)

# ---------------- 校验 ----------------
REQUIRED = {
    "fs/exec.c": ["ksu_handle_execveat", "ksu_handle_post_execveat"],
    "fs/open.c": ["ksu_handle_faccessat"],
    "fs/stat.c": ["ksu_handle_stat", "ksu_handle_newfstat_ret", "ksu_handle_fstat64_ret"],
    "kernel/reboot.c": ["ksu_handle_sys_reboot"],
}
bad = []
for path, syms in REQUIRED.items():
    with open(f"{ROOT}/{path}", encoding="utf-8") as f:
        s = f.read()
    for sym in syms:
        if sym not in s:
            bad.append(f"{path}: {sym}")

for h in HITS:
    print("  +", h)
if bad:
    raise SystemExit("[!] 校验失败: " + ", ".join(bad))
print(f"[+] Manual Hook 插桩完成，{len(HITS)} 处改动")
