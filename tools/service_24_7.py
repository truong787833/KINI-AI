import os
import sys
import time
import subprocess
import re
import signal
import threading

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
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    py_exe = sys.executable.replace("pythonw.exe", "python.exe")
    err_log = open(os.path.join(LOG_DIR, "backend_error.log"), "w", encoding="utf-8")
    proc = subprocess.Popen(
        [py_exe, os.path.join(BASE_DIR, "run.py")],
        cwd=BASE_DIR,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=err_log,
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

def acquire_single_instance_lock():
    """Đảm bảo chỉ có 1 tiến trình service_24_7.py chạy tại một thời điểm trên Windows."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        mutex = kernel32.CreateMutexW(None, False, "Local\\KINI_AI_Service_24_7_Mutex")
        if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            return None
        return mutex
    except Exception:
        return True


def register_windows_shutdown_handlers(shutting_down: threading.Event, on_shutdown):
    """Bắt sự kiện tắt máy/đăng xuất của Windows cho cả python.exe và pythonw.exe."""
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        user32 = ctypes.windll.user32

        # 1. Console control handler (cho python.exe: CTRL_CLOSE/LOGOFF/SHUTDOWN)
        HANDLER_ROUTINE = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)

        def _ctrl_handler(ctrl_type):
            if ctrl_type in (0, 1, 2, 5, 6):
                shutting_down.set()
                on_shutdown(f"Windows Ctrl Event ({ctrl_type})")
                return True
            return False

        ctrl_cb = HANDLER_ROUTINE(_ctrl_handler)
        kernel32.SetConsoleCtrlHandler(ctrl_cb, True)
        # Giữ tham chiếu tránh bị GC thu hồi
        register_windows_shutdown_handlers._ctrl_cb = ctrl_cb

        # 2. Hidden top-level window (cho pythonw.exe nhận WM_QUERYENDSESSION / WM_ENDSESSION)
        def _wnd_loop():
            WM_QUERYENDSESSION = 0x0011
            WM_ENDSESSION = 0x0016
            WNDPROC = ctypes.WINFUNCTYPE(
                ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t
            )
            user32.DefWindowProcW.argtypes = [
                ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t
            ]
            user32.DefWindowProcW.restype = ctypes.c_ssize_t

            def _wnd_proc(hwnd, msg, wparam, lparam):
                if msg in (WM_QUERYENDSESSION, WM_ENDSESSION):
                    shutting_down.set()
                    on_shutdown(f"Windows Session End (0x{msg:04X})")
                    return 1
                return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

            wnd_cb = WNDPROC(_wnd_proc)

            class WNDCLASSW(ctypes.Structure):
                _fields_ = [
                    ("style", wintypes.UINT),
                    ("lpfnWndProc", WNDPROC),
                    ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int),
                    ("hInstance", wintypes.HINSTANCE),
                    ("hIcon", wintypes.HICON),
                    ("hCursor", wintypes.HICON),
                    ("hbrBackground", wintypes.HBRUSH),
                    ("lpszMenuName", wintypes.LPCWSTR),
                    ("lpszClassName", wintypes.LPCWSTR),
                ]

            hinst = kernel32.GetModuleHandleW(None)
            cls_name = f"KiniServiceShutdownWatcher_{os.getpid()}"
            wc = WNDCLASSW()
            wc.lpfnWndProc = wnd_cb
            wc.hInstance = hinst
            wc.lpszClassName = cls_name
            user32.RegisterClassW(ctypes.byref(wc))

            hwnd = user32.CreateWindowExW(
                0x00000080,  # WS_EX_TOOLWINDOW
                cls_name,
                cls_name,
                0,
                0, 0, 0, 0,
                None, None, hinst, None
            )
            if not hwnd:
                return

            msg = wintypes.MSG()
            while not shutting_down.is_set():
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))

        t = threading.Thread(target=_wnd_loop, daemon=True)
        t.start()
    except Exception as e:
        log(f"Không thể đăng ký Windows shutdown watcher: {e}")


def is_port_8000_open():
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", 8000)) == 0


def main():
    _mutex = acquire_single_instance_lock()
    if _mutex is None:
        log("Đã có một phiên bản service_24_7.py khác đang chạy. Bỏ qua khởi chạy trùng.")
        return

    if is_port_8000_open():
        log("Cổng 8000 đã có tiến trình KINI AI đang chạy. Bỏ qua khởi chạy trùng.")
        return

    log("==================================================")
    log("  KINI AI - DỊCH VỤ GIÁM SÁT & DUY TRÌ 24/24")
    log("==================================================")

    shutting_down = threading.Event()
    backend_proc = start_backend()
    time.sleep(2)
    tunnel_proc = start_cloudflared()
    hotkey_proc = start_hotkey()

    current_url = None
    terminate_lock = threading.Lock()

    def stop_children(reason="tín hiệu dừng"):
        with terminate_lock:
            shutting_down.set()
            log(f"Nhận {reason}. Đang dọn dẹp tiến trình con để tắt an toàn...")
            for proc in (backend_proc, tunnel_proc, hotkey_proc):
                try:
                    if proc and proc.poll() is None:
                        proc.terminate()
                except Exception:
                    pass

    def cleanup(signum, frame):
        stop_children(f"signal {signum}")
        sys.exit(0)

    signal.signal(signal.SIGINT, cleanup)
    signal.signal(signal.SIGTERM, cleanup)
    register_windows_shutdown_handlers(shutting_down, stop_children)

    # Mã thoát đặc trưng khi Windows đang tắt session (0xC0000142, 0x40010004)
    SHUTDOWN_EXIT_CODES = {3221225794, -1073741502, 1073807364}
    consecutive_backend_failures = 0

    while not shutting_down.wait(3):
        try:
            if shutting_down.is_set():
                break

            # 1. Kiểm tra Backend
            if backend_proc.poll() is not None:
                rc = backend_proc.returncode
                if rc in SHUTDOWN_EXIT_CODES or shutting_down.is_set():
                    stop_children(f"mã thoát tắt hệ thống ({rc})")
                    break
                consecutive_backend_failures += 1
                if consecutive_backend_failures >= 5 and is_port_8000_open():
                    log("[DỪNG] Cổng 8000 đã bị tiến trình khác chiếm sau nhiều lần thử. Dừng giám sát để tránh lặp.")
                    stop_children("xung đột cổng 8000")
                    break
                log(f"[CẢNH BÁO] Backend bị dừng (Code: {rc}). Đang tự động khởi động lại...")
                backend_proc = start_backend()
            else:
                consecutive_backend_failures = 0

            if shutting_down.is_set():
                break

            # 2. Kiểm tra Cloudflared
            if tunnel_proc.poll() is not None:
                rc = tunnel_proc.returncode
                if rc in SHUTDOWN_EXIT_CODES or shutting_down.is_set():
                    stop_children(f"mã thoát tắt hệ thống ({rc})")
                    break
                log(f"[CẢNH BÁO] Cloudflared bị dừng (Code: {rc}). Đang tự động khởi động lại...")
                tunnel_proc = start_cloudflared()

            if shutting_down.is_set():
                break

            # 3. Kiểm tra Hotkey
            if hotkey_proc and hotkey_proc.poll() is not None:
                if hotkey_proc.returncode in SHUTDOWN_EXIT_CODES or shutting_down.is_set():
                    stop_children(f"mã thoát tắt hệ thống ({hotkey_proc.returncode})")
                    break
                hotkey_proc = start_hotkey()

            # 4. Lấy URL đường dẫn trực tuyến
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
            if shutting_down.wait(5):
                break

    stop_children("kết thúc vòng lặp")

if __name__ == "__main__":
    main()
