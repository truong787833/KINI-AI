import os
import sys
import time
import subprocess
import re
import signal

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TOOLS_DIR = os.path.join(BASE_DIR, "tools")
CLOUDFLARED_EXE = os.path.join(TOOLS_DIR, "cloudflared.exe")
LOG_DIR = BASE_DIR
CLOUDFLARE_LOG = os.path.join(LOG_DIR, "cloudflared.log")
SERVICE_LOG = os.path.join(LOG_DIR, "service_24_7.log")
ACTIVE_URL_FILE = os.path.join(LOG_DIR, "active_online_url.txt")

def log(msg):
    t = time.strftime("%Y-%m-%d %H:%M:%S")
    formatted = f"[{t}] {msg}"
    print(formatted)
    try:
        with open(SERVICE_LOG, "a", encoding="utf-8") as f:
            f.write(formatted + "\n")
    except Exception:
        pass

def extract_tunnel_url():
    if not os.path.exists(CLOUDFLARE_LOG):
        return None
    try:
        with open(CLOUDFLARE_LOG, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        urls = re.findall(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com", content)
        if urls:
            return urls[-1]
    except Exception as e:
        log(f"Lỗi đọc cloudflared log: {e}")
    return None

def start_backend():
    log("Đang khởi động Backend KINI AI (FastAPI / Uvicorn)...")
    env = os.environ.copy()
    env["PORT"] = "8000"  # Chống tự động mở popup trình duyệt
    env["KINI_HOST"] = "127.0.0.1"  # Chỉ lắng nghe cục bộ, tránh cảnh báo Tường lửa Windows
    py_exe = sys.executable.replace("pythonw.exe", "python.exe")
    proc = subprocess.Popen(
        [py_exe, os.path.join(BASE_DIR, "run.py")],
        cwd=BASE_DIR,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    )
    log(f"Backend PID: {proc.pid}")
    return proc

def start_cloudflared():
    log("Đang khởi động Cloudflare Tunnel...")
    # Xóa log cũ để nhận URL mới nhất
    if os.path.exists(CLOUDFLARE_LOG):
        try:
            os.remove(CLOUDFLARE_LOG)
        except Exception:
            pass

    token_file = os.path.join(BASE_DIR, "cloudflare_token.txt")
    custom_token = ""
    if os.path.exists(token_file):
        try:
            with open(token_file, "r", encoding="utf-8") as f:
                custom_token = f.read().strip()
        except Exception:
            pass

    if custom_token:
        log("Đang vận hành Cloudflare Tunnel Cố Định Vĩnh Viễn (Named Tunnel với Token)...")
        cmd = [
            CLOUDFLARED_EXE,
            "tunnel",
            "run",
            "--token", custom_token,
            "--logfile", CLOUDFLARE_LOG,
            "--loglevel", "info"
        ]
    else:
        cmd = [
            CLOUDFLARED_EXE,
            "tunnel",
            "--url", "http://127.0.0.1:8000",
            "--logfile", CLOUDFLARE_LOG,
            "--loglevel", "info"
        ]
    proc = subprocess.Popen(
        cmd,
        cwd=BASE_DIR,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    )
    log(f"Cloudflare Tunnel PID: {proc.pid}")
    return proc

def start_hotkey():
    hotkey_script = os.path.join(TOOLS_DIR, "kini_hotkey.pyw")
    if not os.path.exists(hotkey_script):
        return None
    pyw = sys.executable.replace("python.exe", "pythonw.exe")
    if not os.path.exists(pyw):
        pyw = sys.executable
    proc = subprocess.Popen(
        [pyw, hotkey_script],
        cwd=BASE_DIR,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    )
    log(f"Global Desktop Hotkey Listener PID: {proc.pid}")
    return proc

def sync_netlify_portal(target_url: str):
    """Cập nhật tự động thư mục netlify_portal và đẩy lên Netlify nếu có netlify_config.json"""
    portal_dir = os.path.join(BASE_DIR, "netlify_portal")
    os.makedirs(portal_dir, exist_ok=True)
    redirects_path = os.path.join(portal_dir, "_redirects")
    index_path = os.path.join(portal_dir, "index.html")
    try:
        with open(redirects_path, "w", encoding="utf-8") as f:
            f.write(f"/*  {target_url}/:splat  302!\n")
        if os.path.exists(index_path):
            with open(index_path, "r", encoding="utf-8") as f:
                html = f.read()
            html = re.sub(r'https://[a-zA-Z0-9-]+\.trycloudflare\.com', target_url, html)
            with open(index_path, "w", encoding="utf-8") as f:
                f.write(html)
    except Exception as e:
        log(f"Lỗi cập nhật netlify_portal: {e}")

    cfg_path = os.path.join(BASE_DIR, "netlify_config.json")
    if os.path.exists(cfg_path):
        try:
            import json, zipfile, io, requests
            with open(cfg_path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            site_id = cfg.get("site_id", "").strip()
            token = cfg.get("token", "").strip()
            if site_id and token:
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                    zf.write(redirects_path, "_redirects")
                    if os.path.exists(index_path):
                        zf.write(index_path, "index.html")
                buf.seek(0)
                r = requests.post(
                    f"https://api.netlify.com/api/v1/sites/{site_id}/deploys",
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/zip"},
                    data=buf.read(),
                    timeout=15
                )
                if r.status_code in (200, 201):
                    log(f"[NETLIFY] Đã tự động đồng bộ link mới lên https://kini-ai-chat.netlify.app thành công!")
                else:
                    log(f"[NETLIFY] Lỗi đồng bộ HTTP {r.status_code}: {r.text[:150]}")
        except Exception as e:
            log(f"[NETLIFY] Lỗi deploy tự động: {e}")

def main():
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", 8000)) == 0:
            log("Cổng 8000 đã có tiến trình KINI AI đang chạy. Bỏ qua khởi chạy trùng.")
            return

    log("==================================================")
    log("  KINI AI - DỊCH VỤ GIÁM SÁT & DUY TRÌ 24/24")
    log("==================================================")

    backend_proc = start_backend()
    time.sleep(2)
    tunnel_proc = start_cloudflared()
    hotkey_proc = start_hotkey()

    current_url = None

    def cleanup(signum, frame):
        log("Nhận tín hiệu dừng dịch vụ. Đang dọn dẹp tiến trình con...")
        try:
            if backend_proc and backend_proc.poll() is None:
                backend_proc.terminate()
            if tunnel_proc and tunnel_proc.poll() is None:
                tunnel_proc.terminate()
            if hotkey_proc and hotkey_proc.poll() is None:
                hotkey_proc.terminate()
        except Exception:
            pass
        sys.exit(0)

    signal.signal(signal.SIGINT, cleanup)
    signal.signal(signal.SIGTERM, cleanup)

    check_count = 0
    while True:
        try:
            time.sleep(3)
            check_count += 1

            # 1. Kiểm tra Backend
            if backend_proc.poll() is not None:
                log(f"[CẢNH BÁO] Backend bị dừng (Code: {backend_proc.returncode}). Đang tự động khởi động lại...")
                backend_proc = start_backend()

            # 2. Kiểm tra Cloudflared
            if tunnel_proc.poll() is not None:
                log(f"[CẢNH BÁO] Cloudflared bị dừng (Code: {tunnel_proc.returncode}). Đang tự động khởi động lại...")
                tunnel_proc = start_cloudflared()

            # 3. Kiểm tra Hotkey
            if hotkey_proc and hotkey_proc.poll() is not None:
                hotkey_proc = start_hotkey()

            # 3. Lấy URL đường dẫn trực tuyến
            new_url = extract_tunnel_url()
            if new_url and new_url != current_url:
                current_url = new_url
                log(f"[THÀNH CÔNG] ĐƯỜNG DẪN ONLINE 24/24 MỚI: {current_url}")
                try:
                    with open(ACTIVE_URL_FILE, "w", encoding="utf-8") as f:
                        f.write(f"{current_url}\nCập nhật lúc: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
                except Exception:
                    pass
                sync_netlify_portal(current_url)

        except Exception as e:
            log(f"Lỗi trong vòng lặp giám sát: {e}")
            time.sleep(5)

if __name__ == "__main__":
    main()
