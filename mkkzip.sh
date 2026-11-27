#!/bin/sh
# 把编好的内核和 AnyKernel3 打成一个卡刷包
# 用法: sh mkkzip.sh /path/to/Image.gz-dtb
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
AK3="$HERE/ak3-dipper"
IMG=${1:-}

if [ -z "$IMG" ]; then
	echo "用法: sh mkkzip.sh <Image.gz-dtb 路径>"
	echo "内核一般在 out/arch/arm64/boot/Image.gz-dtb"
	exit 1
fi

[ -f "$IMG" ] || { echo "[!] 找不到 $IMG"; exit 1; }

# 认准镜像，避免把 boot.img 之类塞进去
if ! head -c4 "$IMG" | od -An -tx1 | grep -q "1f 8b"; then
	echo "[!] $IMG 不是 gzip 文件，Image.gz-dtb 应该是 gzip 压缩的"
	head -c4 "$IMG" | od -An -tx1
	exit 1
fi

cp "$IMG" "$AK3/Image.gz-dtb"
OUT="$HERE/BakaSU-dipper-$(date +%Y%m%d-%H%M).zip"
rm -f "$OUT"

if command -v zip >/dev/null 2>&1; then
	(cd "$AK3" && zip -r9 "$OUT" . -x '.git/*' >/dev/null)
else
	# 没有 zip 就用 python 兜底
	python3 - "$AK3" "$OUT" <<'PY'
import os, sys, zipfile
root, out = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for dirpath, _, files in os.walk(root):
        for f in files:
            full = os.path.join(dirpath, f)
            z.write(full, os.path.relpath(full, root))
PY
fi

echo "[+] 打包完成: $OUT"
echo "    大小: $(du -h "$OUT" | cut -f1)"
echo "    内含内核: $(stat -c%s "$AK3/Image.gz-dtb" | numfmt --to=iec)B"
