from accounts import load_accounts
import os
import subprocess
import sys
import threading
import time

# Mở song song mọi tài khoản trong accounts.json, mỗi tài khoản một tiến trình + một profile riêng.
#   python run_all.py                  -> tất cả tài khoản Facebook + TikTok
#   python run_all.py facebook         -> chỉ Facebook
#   python run_all.py tiktok acc2      -> chỉ tài khoản acc2 của TikTok

SCRIPTS = {"facebook": "test_fb_login.py", "tiktok": "test_tiktok_login.py"}
LAUNCH_DELAY_S = 5  # giãn cách giữa các lần mở trình duyệt để tránh quá tải

print_lock = threading.Lock()


def relay_output(proc, tag):
    # Đọc log của tiến trình con, gắn tên tài khoản vào đầu mỗi dòng để không bị lẫn
    for line in proc.stdout:
        line = line.rstrip()
        if not line:
            continue
        if not line.startswith(tag):
            line = f"{tag} {line}"
        with print_lock:
            print(line, flush=True)


def main():
    # Khi log bị chuyển hướng ra file/pipe, Windows mặc định dùng bảng mã cũ (cp950...) không in được tiếng Việt
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    platforms = [sys.argv[1]] if len(sys.argv) > 1 else list(SCRIPTS)
    only = set(sys.argv[2:])

    # Tiến trình con in ngay từng dòng (không đệm) và dùng UTF-8 cho tiếng Việt
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")

    procs, threads = [], []
    for platform in platforms:
        for acc in load_accounts(platform):
            if only and acc["name"] not in only:
                continue
            tag = f"[{platform}/{acc['name']}]"
            print(f"Mo {platform}/{acc['name']} ...")
            if procs:
                time.sleep(LAUNCH_DELAY_S)
            proc = subprocess.Popen(
                [sys.executable, SCRIPTS[platform], acc["name"]],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", env=env)
            t = threading.Thread(target=relay_output, args=(proc, tag), daemon=True)
            t.start()
            procs.append(proc)
            threads.append(t)

    for proc in procs:
        proc.wait()
    for t in threads:
        t.join()


if __name__ == "__main__":
    main()
