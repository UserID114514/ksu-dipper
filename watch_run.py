#!/usr/bin/env python3
"""盯 GitHub Actions 构建，跑完把 artifact 拉下来。"""
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
import zipfile

TOK = os.environ["GH_TOKEN"]
REPO = "UserID114514/ksu-dipper"
OUTDIR = "/root/workspace/ksu-dipper/artifacts"
MAX_WAIT = 100 * 60


def api(path, method="GET", data=None):
    req = urllib.request.Request(
        "https://api.github.com" + path, method=method,
        data=json.dumps(data).encode() if data else None,
        headers={"Authorization": "token " + TOK,
                 "Accept": "application/vnd.github+json",
                 "User-Agent": "dsh"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def get_run():
    _, d = api(f"/repos/{REPO}/actions/runs?per_page=1")
    runs = d.get("workflow_runs") or []
    return runs[0] if runs else None


def job_steps(run_id):
    _, d = api(f"/repos/{REPO}/actions/runs/{run_id}/jobs")
    for j in d.get("jobs") or []:
        yield j


def download_artifacts(run_id):
    os.makedirs(OUTDIR, exist_ok=True)
    _, d = api(f"/repos/{REPO}/actions/runs/{run_id}/artifacts")
    arts = d.get("artifacts") or []
    if not arts:
        print("没有 artifact")
        return
    for a in arts:
        name, url = a["name"], a["archive_download_url"]
        req = urllib.request.Request(url, headers={"Authorization": "token " + TOK,
                                                   "User-Agent": "dsh"})
        try:
            with urllib.request.urlopen(req) as r:
                blob = r.read()
        except urllib.error.HTTPError as e:
            print(f"[!] {name} 下载失败: {e.code}")
            continue
        zpath = os.path.join(OUTDIR, name + ".zip")
        with open(zpath, "wb") as f:
            f.write(blob)
        print(f"[+] {name}: {len(blob)/1048576:.1f} MB -> {zpath}")
        try:
            with zipfile.ZipFile(io.BytesIO(blob)) as z:
                for n in z.namelist():
                    print("     ", n)
                z.extractall(OUTDIR)
        except zipfile.BadZipFile:
            print("     (不是 zip，可能被跳过了)")


def main():
    start = time.time()
    while True:
        run = get_run()
        if not run:
            time.sleep(30)
            continue
        status, concl = run["status"], run["conclusion"]
        el = int(time.time() - start)
        print(f"[{el//60:02d}:{el%60:02d}] {status} / {concl}", flush=True)

        if status == "completed":
            print("URL:", run["html_url"])
            for j in job_steps(run["id"]):
                print(f'  job: {j["name"]} -> {j["conclusion"]}')
                for s in j.get("steps") or []:
                    print(f'     {s["number"]:2}. {s["conclusion"]:10} {s["name"]}')
            if concl == "success":
                download_artifacts(run["id"])
            print("DONE")
            return
        if el > MAX_WAIT:
            print("TIMEOUT 还卡在", status)
            return
        time.sleep(60)


if __name__ == "__main__":
    main()
