#!/usr/bin/env python3
"""盯 GitHub Actions 构建，跑完把 artifact 拉下来；失败时自动捞日志。"""
import io
import json
import os
import time
import urllib.error
import urllib.request
import zipfile

TOK = os.environ["GH_TOKEN"]
REPO = "UserID114514/ksu-dipper"
OUTDIR = "/root/workspace/ksu-dipper/artifacts"
MAX_WAIT = 110 * 60


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def api(path):
    req = urllib.request.Request(
        "https://api.github.com" + path,
        headers={"Authorization": "token " + TOK,
                 "Accept": "application/vnd.github+json",
                 "User-Agent": "dsh"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def signed_get(url):
    """GitHub 返回 302 到签名 URL，那个 URL 不能再带 Authorization。"""
    req = urllib.request.Request(url, headers={"Authorization": "token " + TOK,
                                               "User-Agent": "dsh"})
    try:
        with OPENER.open(req) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code != 302:
            raise
        loc = e.headers["Location"]
    with urllib.request.urlopen(urllib.request.Request(loc, headers={"User-Agent": "dsh"})) as r:
        return r.read()


def latest_run():
    _, d = api(f"/repos/{REPO}/actions/runs?per_page=1")
    runs = d.get("workflow_runs") or []
    return runs[0] if runs else None


def download_artifacts(run_id):
    os.makedirs(OUTDIR, exist_ok=True)
    _, d = api(f"/repos/{REPO}/actions/runs/{run_id}/artifacts")
    for a in d.get("artifacts") or []:
        name = a["name"]
        try:
            blob = signed_get(a["archive_download_url"])
        except Exception as e:  # noqa: BLE001
            print(f"[!] {name} 下载失败: {e}")
            continue
        zpath = os.path.join(OUTDIR, name + ".zip")
        with open(zpath, "wb") as f:
            f.write(blob)
        print(f"[+] {name}: {len(blob)/1048576:.1f} MB")
        try:
            with zipfile.ZipFile(io.BytesIO(blob)) as z:
                for n in z.namelist():
                    print("     ", n)
                z.extractall(OUTDIR)
        except zipfile.BadZipFile:
            print("     (不是 zip)")


def grab_log(job_id, label):
    try:
        blob = signed_get(f"https://api.github.com/repos/{REPO}/actions/jobs/{job_id}/logs")
    except Exception as e:  # noqa: BLE001
        print(f"[!] {label} 日志取不到: {e}")
        return
    path = os.path.join(OUTDIR, f"log-{label}.txt")
    with open(path, "wb") as f:
        f.write(blob)
    lines = blob.decode("utf-8", "replace").splitlines()
    hits = [l for l in lines if "error:" in l or "Error " in l or "::error" in l]
    print(f"[log] {label} -> {path} ({len(lines)} 行)")
    for l in hits[-25:]:
        print("   ", l.split("Z ", 1)[-1][:200])


def main():
    start = time.time()
    while True:
        run = latest_run()
        if not run:
            time.sleep(30)
            continue
        status, concl = run["status"], run["conclusion"]
        el = int(time.time() - start)
        print(f"[{el//60:02d}:{el%60:02d}] {status} / {concl}", flush=True)

        if status == "completed":
            print("URL:", run["html_url"])
            _, d = api(f"/repos/{REPO}/actions/runs/{run['id']}/jobs")
            for j in d.get("jobs") or []:
                print(f'  job {j["name"]}: {j["conclusion"]}')
                for s in j.get("steps") or []:
                    mark = "OK " if s["conclusion"] == "success" else s["conclusion"]
                    print(f'     {s["number"]:2}. {mark:10} {s["name"]}')
                if j["conclusion"] != "success":
                    grab_log(j["id"], j["name"].replace("/", "_"))
            download_artifacts(run["id"])
            print("DONE")
            return
        if el > MAX_WAIT:
            print("TIMEOUT")
            return
        time.sleep(60)


if __name__ == "__main__":
    main()
