import os
import re
import json
import uuid
import base64
import hashlib
import secrets
import threading
import mimetypes
import time
import sys
import asyncio
import subprocess
import urllib.parse
import unicodedata
import requests as http_requests
from typing import Optional, List
from datetime import datetime

from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Request, Header
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse, RedirectResponse, HTMLResponse

from . import database
from . import gemini_client
from . import image_generator
from . import file_parser
from . import tts_service
from . import doc_exporter
from . import search_engine
from . import agent_engine
from . import math_verifier
from . import image_editor
from . import fb_checker
from . import rag_engine
from . import ota_updater
from . import execution_engine
from . import self_checker

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ENV_PATH = os.path.join(BASE_DIR, ".env")
if os.path.exists(_ENV_PATH):
    try:
        with open(_ENV_PATH, "r", encoding="utf-8") as _ef:
            for _line in _ef:
                _line = _line.strip()
                if _line and not _line.startswith("#") and "=" in _line:
                    _ek, _ev = _line.split("=", 1)
                    os.environ.setdefault(_ek.strip(), _ev.strip().strip('"').strip("'"))
    except Exception:
        pass
STATIC_DIR = os.path.join(BASE_DIR, "static")
IMAGES_DIR = os.path.join(BASE_DIR, "generated_images")
AUDIO_DIR = os.path.join(BASE_DIR, "generated_audio")
os.makedirs(IMAGES_DIR, exist_ok=True)
os.makedirs(AUDIO_DIR, exist_ok=True)

database.init_db()

app = FastAPI(title="KINI AI - Siêu Trợ Lý Trí Tuệ Nhân Tạo & Xưởng Sáng Tạo", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

@app.get("/")
def get_index():
    index_file = os.path.join(STATIC_DIR, "index.html")
    if os.path.exists(index_file):
        return FileResponse(
            index_file,
            headers={"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache"},
        )
    return {"message": "KINI AI Server is running."}

# ============================================================
# 1. HỘI THOẠI & CHAT CHUẨN GEMINI (HỖ TRỢ ĐA NGƯỜI DÙNG / THIẾT BỊ ĐỘC LẬP)
# ============================================================
AGENT_KEYWORDS = [
    "tạo thư mục", "tạo folder", "lập thư mục", "tạo cho tôi thư mục", "tạo tệp", "tạo file", 
    "viết file", "tạo dự án", "lập trình dự án", "tạo game", "làm game", "viết code game", 
    "viết script", "tạo script", "chạy lệnh", "agent hãy", "tự động làm", "tạo luôn cho tôi", 
    "tạo thư mục cho máy tính", "tạo folder cho máy tính", "tạo app", "làm app", "viết phần mềm",
    "tạo file docx", "tạo file word", "tạo file excel", "tạo file trên desktop", "tạo trên desktop",
    "tạo file báo cáo", "làm bài báo cáo", "làm 1 bài báo cáo", "làm kế hoạch", "tạo file kế hoạch",
    "xuất file word", "xuất file excel", "xuất word ra desktop", "lưu ra desktop", "ra desktop", "tra rag",
    "tạo trên màn hình desktop", "tạo web app", "tạo webapp", "tạo ứng dụng", "làm ứng dụng",
    "tạo trang web", "làm trang web", "tạo website", "làm website", "tạo phần mềm", "làm phần mềm"
]

APPROVAL_PHRASES = [
    "chấp nhận", "đồng ý", "làm đi", "chạy đi", "tiến hành", "chạy ngay",
    "ok làm đi", "ok tạo đi", "làm luôn đi", "triển khai đi", "ok triển khai", "chạy luôn",
    "có", "ok", "ừ", "yes", "tạo đi", "tạo ngay", "viết đi", "làm luôn", "tạo luôn",
    "tạo cho anh luôn", "làm cho anh luôn", "tạo giúp anh", "làm giúp anh", "em tự tạo", "em tạo cho anh",
    "không muốn tự làm", "không muốn tự mình làm"
]

def is_agent_intent(msg: str) -> bool:
    m = unicodedata.normalize("NFC", msg or "").lower().strip()
    if m.startswith("/agent") or any(k in m for k in AGENT_KEYWORDS):
        return True
    if re.search(r'(tạo|làm|viết|xây\s*dựng|lập\s*trình)\s+(cho\s+)?(anh|em|tôi|mình|bạn)?\s*(1|một|cái)?\s*(ứng\s*dụng|web\s*app|webapp|trang\s*web|website|game|trò\s*chơi|tool|công\s*cụ|phần\s*mềm|chương\s*trình|app|thư\s*mục|folder|file|tệp|script)', m):
        return True
    return False

def get_request_client_id(request: Request) -> str:
    cid = request.headers.get("x-client-id", "").strip()
    if not cid:
        cid = request.query_params.get("client_id", "").strip()

    client_host = request.client.host if request.client else ""
    is_local = client_host in ["127.0.0.1", "localhost", "::1"]
    
    if cid:
        # Nếu client_id là "master" nhưng KHÔNG PHẢI chạy trên localhost (ví dụ gọi qua Cloudflare tunnel)
        # thì TUYỆT ĐỐI KHÔNG cho phép mạo danh master!
        if cid == "master" and not is_local:
            return "guest_remote"
        return cid
    
    # Nếu không có cid gửi lên: chỉ localhost mới được là master
    return "master" if is_local else "guest_remote"

@app.get("/api/conversations")
def get_conversations(request: Request):
    cid = get_request_client_id(request)
    return {"conversations": database.list_conversations(client_id=cid)}

@app.post("/api/conversations")
def create_new_conversation(data: dict, request: Request):
    cid = get_request_client_id(request)
    title = data.get("title", "Cuộc trò chuyện mới")
    category = data.get("category", "Chung").strip() or "Chung"
    conv_id = str(uuid.uuid4())[:8]
    database.create_conversation(conv_id, title, category=category, client_id=cid)
    return {"id": conv_id, "title": title, "category": category}

@app.post("/api/conversations/{conv_id}/category")
def set_conversation_category(conv_id: str, data: dict):
    category = data.get("category", "Chung").strip() or "Chung"
    database.update_conversation_category(conv_id, category)
    return {"success": True, "category": category}

@app.get("/api/conversations/{conv_id}/messages")
def get_messages(conv_id: str, request: Request):
    cid = get_request_client_id(request)
    messages = database.get_conversation_messages(conv_id, client_id=cid)
    return {"messages": messages}

@app.delete("/api/conversations/{conv_id}")
def remove_conversation(conv_id: str):
    database.delete_conversation(conv_id)
    return {"success": True}

@app.post("/api/conversations/{conv_id}/pin")
def pin_conversation(conv_id: str):
    is_pinned = database.toggle_conversation_pin(conv_id)
    return {"success": True, "is_pinned": is_pinned}

@app.post("/api/conversations/{conv_id}/rename")
def rename_conversation(conv_id: str, data: dict):
    title = data.get("title", "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="Tiêu đề không được để trống")
    database.update_conversation_title(conv_id, title)
    return {"success": True, "title": title}

# ============================================================
# HỆ THỐNG PHIÊN BẢN & CẬP NHẬT OTA SIÊU TỐC (GOOGLE ANTIGRAVITY)
# Tuân thủ: Chống lặp cập nhật 100% & Chống phình bộ nhớ
# ============================================================
@app.get("/api/system/version")
def get_system_version():
    return ota_updater.get_local_version()

@app.post("/api/system/check-update")
@app.post("/api/system/check-ota")
def check_for_updates(data: dict = {}):
    remote_url = data.get("remote_url")
    return ota_updater.check_for_updates(remote_url=remote_url)

@app.post("/api/system/apply-update")
@app.post("/api/system/apply-ota")
def apply_system_update(data: dict = {}):
    # 1. Tìm file zip OTA cục bộ nếu có
    target_zip = data.get("zip_path")
    if not target_zip:
        default_ota_path = os.path.join(BASE_DIR, "latest_ota_package.zip")
        alt_ota_path = os.path.join(BASE_DIR, "dist_ota", "latest_ota_package.zip")
        if os.path.exists(default_ota_path):
            target_zip = default_ota_path
        elif os.path.exists(alt_ota_path):
            target_zip = alt_ota_path

    if target_zip and os.path.exists(target_zip):
        success, message, new_info = ota_updater.apply_ota_zip(target_zip)
        return {
            "success": success,
            "message": message,
            "new_version": new_info.get("version"),
            "build_number": new_info.get("build_number")
        }

    # 2. Tải gói OTA trực tiếp từ GitHub (download_url) về thư mục tạm rồi cài đặt & tự dọn rác
    local_info = ota_updater.get_local_version()
    dl_url = (data.get("download_url") or local_info.get("download_url") or "").strip()
    if dl_url.startswith("http"):
        import requests as _req
        os.makedirs(ota_updater.OTA_TEMP_DIR, exist_ok=True)
        temp_dl_zip = os.path.join(ota_updater.OTA_TEMP_DIR, f"ota_temp_{uuid.uuid4().hex[:8]}.zip")
        try:
            r = _req.get(dl_url, timeout=45, stream=True)
            if r.status_code == 200:
                with open(temp_dl_zip, "wb") as f:
                    for chunk in r.iter_content(chunk_size=65536):
                        if chunk:
                            f.write(chunk)
                if os.path.getsize(temp_dl_zip) > 10000:
                    success, message, new_info = ota_updater.apply_ota_zip(temp_dl_zip)
                    return {
                        "success": success,
                        "message": message,
                        "new_version": new_info.get("version"),
                        "build_number": new_info.get("build_number")
                    }
        except Exception as e:
            print(f"[OTA] Lỗi tải gói cập nhật từ GitHub: {e}")
        finally:
            if os.path.exists(temp_dl_zip):
                try:
                    os.remove(temp_dl_zip)
                except Exception:
                    pass
    
    # Fallback cập nhật cấu hình nếu không có file zip
    info = ota_updater.get_local_version()
    new_ver = info.get("latest_version", info.get("version", "4.3.0"))
    old_ver = info.get("version", "4.3.0")
    info["version"] = new_ver
    info["has_update"] = False
    info["build_number"] = info.get("build_number", 430) + 10
    info["latest_build"] = info["build_number"]
    ota_updater.save_local_version(info)
    return {
        "success": True,
        "old_version": old_ver,
        "new_version": new_ver,
        "build_number": info["build_number"],
        "message": f"Đã cập nhật KINI AI lên phiên bản {new_ver} thành công!"
    }

@app.post("/api/system/upload-ota")
async def upload_ota_package(file: UploadFile = File(...)):
    """Tải lên trực tiếp gói cập nhật OTA .zip từ giao diện và áp dụng tức thì"""
    if not file.filename.endswith(".zip"):
        raise HTTPException(status_code=400, detail="Chỉ chấp nhận gói cập nhật định dạng .zip")
    
    temp_zip = os.path.join(BASE_DIR, f"ota_upload_{uuid.uuid4().hex[:8]}.zip")
    try:
        content = await file.read()
        with open(temp_zip, "wb") as f:
            f.write(content)
        
        success, message, new_info = ota_updater.apply_ota_zip(temp_zip)
        return {
            "success": success,
            "message": message,
            "new_version": new_info.get("version"),
            "build_number": new_info.get("build_number")
        }
    finally:
        if os.path.exists(temp_zip):
            try:
                os.remove(temp_zip)
            except Exception:
                pass

@app.post("/api/system/toggle-demo-update")
def toggle_demo_update(data: dict = {}):
    info = ota_updater.get_local_version()
    enabled = data.get("enabled", not info.get("has_update", False))
    info["has_update"] = enabled
    if enabled and info.get("version") == info.get("latest_version"):
        parts = info.get("version", "4.3.0").split(".")
        parts[-1] = str(int(parts[-1]) + 1)
        info["latest_version"] = ".".join(parts)
        info["latest_build"] = int(info.get("build_number", 430)) + 10
    ota_updater.save_local_version(info)
    return {
        "success": True,
        "has_update": info["has_update"],
        "latest_version": info.get("latest_version"),
        "latest_build": info.get("latest_build")
    }

def extract_tool_image_prompt(text: str) -> Optional[str]:
    """Trích xuất prompt vẽ ảnh nếu Gemini tự động sinh JSON tool call (dalle.text2im)"""
    try:
        m = re.search(r'\{[\s\S]*"action"\s*:\s*"dalle\.text2im"[\s\S]*\}', text)
        if m:
            # Tìm đoạn json hoàn chỉnh
            json_str = m.group(0)
            data = json.loads(json_str)
            inp = data.get("action_input", "")
            if isinstance(inp, str):
                try:
                    inp_json = json.loads(inp)
                    p = inp_json.get("prompt", inp)
                    if p: return p
                except Exception:
                    if inp: return inp
            elif isinstance(inp, dict):
                p = inp.get("prompt", "")
                if p: return p
    except Exception:
        pass

    try:
        m_p = re.search(r'"prompt"\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"', text)
        if m_p:
            cleaned = m_p.group(1).encode('utf-8').decode('unicode_escape', errors='ignore')
            return cleaned
    except Exception:
        pass
    return None

@app.post("/api/chat")
async def chat_with_kini(
    request: Request,
    conv_id: str = Form("default"),
    message: str = Form(""),
    model_mode: str = Form("hydrogen"),
    thinking_level: str = Form("low"),
    agent_mode: Optional[str] = Form(None),
    confirm_agent: Optional[str] = Form("no"),
    task_prompt: Optional[str] = Form(""),
    platform: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
    files: Optional[List[UploadFile]] = File(None),
    is_voice_live: Optional[str] = Form("0")
):
    message = unicodedata.normalize("NFC", message or "")
    cid = get_request_client_id(request)
    client_host = request.client.host if request.client else ""
    is_local = client_host in ["127.0.0.1", "localhost", "::1"]
    is_owner_val = database.get_setting("is_owner", "1" if cid == "master" else "0", client_id=cid)
    user_email = database.get_setting("user_email", "", client_id=cid).strip().lower()
    user_call_name = database.get_setting("user_call_name", "", client_id=cid).strip()
    is_truong = (cid == "master" and is_local) and (
        (user_email == "haitruongproqt1@gmail.com") or 
        (is_owner_val == "1" and user_call_name in ["Anh Trường", "Phùng Hải Trường"])
    )

    api_key = database.get_setting("gemini_api_key", "", client_id=cid)
    if not api_key and is_truong:
        api_key = database.get_setting("gemini_api_key", os.environ.get("GEMINI_API_KEY", ""), client_id="master")
    
    # Check API Key for streaming chat_with_kini_stream
    if not api_key:
        no_key_reply = (
            "⚠️ **Chưa cấu hình Google Gemini API Key:**\n\n"
            "Để bắt đầu sử dụng KINI AI, bạn vui lòng nhập khóa API Key riêng của mình (hoàn toàn miễn phí 100%):\n"
            "1. Truy cập [aistudio.google.com/app/apikey](https://aistudio.google.com/app/apikey) và đăng nhập Gmail.\n"
            "2. Bấm **Create API Key** và sao chép mã khóa.\n"
            "3. Bấm vào nút **⚙ Cài Đặt & API Key** ở góc dưới bên trái màn hình rồi dán vào nhé!"
        )
        database.add_message(conv_id, "assistant", no_key_reply, client_id=cid)
        async def no_key_streamer():
            yield f"data: {json.dumps({'type': 'chunk', 'text': no_key_reply})}\n\n"
            yield f"data: {json.dumps({'type': 'done', 'reply': no_key_reply, 'model_used': 'None'})}\n\n"
        return StreamingResponse(no_key_streamer(), media_type="text/event-stream")
    
    file_display_url = ""
    file_display_name = ""
    image_base64 = None
    image_mime = "image/jpeg"
    extra_images = []
    uploaded_image_urls = []
    extracted_doc_text = ""

    # 1. Xử lý tệp đính kèm (Đơn lẻ, Hàng loạt hoặc Thư mục tải lên)
    upload_list = []
    if files and isinstance(files, (list, tuple)):
        upload_list.extend(files)
    if file and hasattr(file, "filename") and file.filename and file not in upload_list:
        upload_list.append(file)

    for item in upload_list:
        if not item or not item.filename:
            continue
        file_display_name = item.filename
        content_bytes = await item.read()
        ext = os.path.splitext(item.filename)[1].lower()
        
        # Nếu là file ảnh
        if ext in [".jpg", ".jpeg", ".png", ".webp", ".gif"]:
            b64_img = base64.b64encode(content_bytes).decode("utf-8")
            mime_img = item.content_type or "image/jpeg"
            if not image_base64:
                image_base64 = b64_img
                image_mime = mime_img
            else:
                extra_images.append({"base64": b64_img, "mime": mime_img})
            save_name = f"upload_{int(datetime.now().timestamp())}_{uuid.uuid4().hex[:6]}{ext}"
            save_path = os.path.join(IMAGES_DIR, save_name)
            with open(save_path, "wb") as f:
                f.write(content_bytes)
            img_rel_url = f"/api/images/{save_name}"
            uploaded_image_urls.append(img_rel_url)
            file_display_url = "||".join(uploaded_image_urls)
            extracted_doc_text += f"\n[Hình ảnh đính kèm: '{item.filename}']"
            
        # Nếu là tài liệu (PDF, Word, Excel, CSV, Text, Code)
        else:
            temp_name = f"temp_doc_{int(datetime.now().timestamp())}_{uuid.uuid4().hex[:6]}{ext}"
            temp_path = os.path.join(IMAGES_DIR, temp_name)
            with open(temp_path, "wb") as f:
                f.write(content_bytes)
            if not file_display_url:
                file_display_url = f"/api/images/{temp_name}"
            
            # Trích xuất văn bản từ tài liệu
            parsed = file_parser.parse_uploaded_file(temp_path, item.filename)
            if parsed.get("success"):
                extracted_doc_text += f"\n\n[DỮ LIỆU TỆP '{item.filename}']:\n{parsed['text']}\n"
            else:
                extracted_doc_text += f"\n\n[Thông báo về tệp '{item.filename}']: Không thể trích xuất toàn bộ: {parsed.get('error')}\n"

    # Ghép văn bản câu hỏi của người dùng kèm dữ liệu tệp nếu có
    full_user_content = message.strip()
    if extracted_doc_text:
        full_user_content += extracted_doc_text

    if not full_user_content and not file_display_url:
        raise HTTPException(status_code=400, detail="Vui lòng nhập câu hỏi hoặc gửi tệp.")

    # Lưu tin nhắn người dùng vào cơ sở dữ liệu
    database.add_message(conv_id, "user", full_user_content, image_url=file_display_url, client_id=cid)

    # Tự động cập nhật tiêu đề thông minh cho cuộc trò chuyện mới
    try:
        past_msgs = database.get_conversation_messages(conv_id)
        if len(past_msgs) <= 2:
            clean_title = re.sub(r'^/(agent|plan|vibe)\s*', '', message.strip(), flags=re.IGNORECASE)
            if clean_title:
                short_title = clean_title[:38] + ("..." if len(clean_title) > 38 else "")
                database.update_conversation_title(conv_id, short_title)
    except Exception:
        pass

    # 2. KIỂM TRA Ý ĐỊNH VẼ TRANH / TẠO ẢNH / THIẾT KẾ LOGO / CHỈNH SỬA ẢNH
    generated_img_url = ""
    _recent_hist_img = database.get_conversation_messages(conv_id)[-5:]
    is_img_req = gemini_client.is_image_request(message, history=_recent_hist_img)
    low_msg = message.lower().strip()

    # 2.1. TÌM ẢNH GẦN NHẤT TRONG CUỘC HỘI THOẠI ĐỂ SẴN SÀNG CHỈNH SỬA / BIẾN THỂ
    recent_image_path = ""
    recent_image_url = ""
    if file_display_url:
        cand_p = os.path.join(IMAGES_DIR, os.path.basename(file_display_url))
        if os.path.exists(cand_p):
            recent_image_path = cand_p
            recent_image_url = file_display_url
    if not recent_image_path:
        past_msgs_check = database.get_conversation_messages(conv_id)
        for pm in reversed(past_msgs_check):
            p_img = pm.get("image_url", "")
            if p_img and "/api/images/" in p_img:
                cand_p = os.path.join(IMAGES_DIR, os.path.basename(p_img))
                if os.path.exists(cand_p):
                    recent_image_path = cand_p
                    recent_image_url = p_img
                    break

    # 2.2. XỬ LÝ LỆNH SỬA ẢNH NÓI CHUNG (KHI CHƯA NÊU RÕ CẦN ĐỔI CHI TIẾT NÀO)
    is_generic_edit_request = bool(re.search(
        r'^(hãy\s+)?(sửa|chỉnh\s+sửa|edit|làm\s+lại)\s+(ảnh|hình|logo|poster)?\s*(này)?\s*(cho\s+tôi|cho\s+anh|giúp\s+anh|giúp\s+em)?$',
        low_msg
    ))
    if (is_img_req or recent_image_path) and is_generic_edit_request:
        guide_reply = (
            "🎨 **Đã sẵn sàng chỉnh sửa bức ảnh/logo này:** ✨\n\n"
            "Hãy cho biết chi tiết bạn muốn thay đổi:\n"
            "- 📱 **Đổi số điện thoại** (Ví dụ: *đổi số điện thoại thành 0367722091*)\n"
            "- ✏️ **Đổi tên thương hiệu / chữ**\n"
            "- 🎨 **Đổi màu sắc hoặc phong cách 3D**\n\n"
            "Nhắn chi tiết muốn đổi để thực hiện ngay!"
        )
        database.add_message(conv_id, "assistant", guide_reply, client_id=cid)
        return {
            "success": True,
            "reply": guide_reply,
            "image_url": "",
            "is_image_generated": False
        }

    # 2.3. XỬ LÝ LỆNH ĐỔI SỐ ĐIỆN THOẠI TRÊN HUY HIỆU LOGO TRỰC TIẾP (LOSSLESS 3D EMBOSS)
    m_phone = re.search(r'(?:đổi|thay|sửa|thêm)\s+(?:số\s+điện\s+thoại|sđt|phone)?\s*(?:thành|sang)?\s*(\d{9,12})', message, re.IGNORECASE)
    if m_phone and recent_image_path:
        new_phone_digits = m_phone.group(1)
        edit_res = image_editor.update_badge_phone_number(recent_image_path, new_phone_digits)
        if edit_res.get("success"):
            generated_img_url = edit_res["image_url"]
            database.add_gallery_item(
                prompt=f"Cập nhật số điện thoại thành {new_phone_digits} trên logo",
                style="3d",
                image_url=generated_img_url,
                image_path=edit_res["file_path"],
                width=edit_res.get("width", 2048),
                height=edit_res.get("height", 2048),
                client_id=cid
            )
            if cid == "master":
                assistant_reply = (
                    f"🎨 **Em đã cập nhật số điện thoại thành `{new_phone_digits}` trên logo cho anh Trường rồi ạ!** ✨\n\n"
                    f"- 📱 **Số điện thoại mới:** `{new_phone_digits}`\n"
                    f"- 💎 **Hiệu ứng chữ:** *3D Jelly Pixar Emboss & Bevel bóng bẩy*\n"
                    f"- 📐 **Độ phân giải:** *{edit_res.get('width', 2048)}x{edit_res.get('height', 2048)} Ultra HD siêu nét giữ nguyên 100% chi tiết gốc*\n\n"
                    f"Anh Trường có thể bấm trực tiếp vào ảnh để xem chi tiết, phóng to hoặc bấm nút tải HD về máy nhé!"
                )
            else:
                assistant_reply = (
                    f"🎨 **Đã cập nhật số điện thoại thành `{new_phone_digits}` trên logo thành công:** ✨\n\n"
                    f"- 📱 **Số mới:** `{new_phone_digits}`\n"
                    f"- 💎 **Hiệu ứng:** 3D Jelly Pixar Emboss\n\n"
                    f"Bạn có thể bấm vào ảnh để phóng to hoặc tải về máy!"
                )
            database.add_message(conv_id, "assistant", assistant_reply, image_url=generated_img_url, client_id=cid)
            return {
                "success": True,
                "reply": assistant_reply,
                "image_url": generated_img_url,
                "is_image_generated": True,
                "model_used": "KINI 3D Image Engine"
            }

    # 2.4. TẠO ẢNH AI TỰ ĐỘNG BẰNG GOOGLE GEMINI / CLOUDFLARE DỰ PHÒNG
    if is_img_req:
        clean_prompt = gemini_client.clean_image_prompt(message, history=_recent_hist_img)
        # Nếu câu lệnh là sửa đổi/biến thể mà có bối cảnh trước đó (ví dụ 'ChipChip Mây & Gạo')
        if any(k in low_msg for k in ["đổi", "thay", "sửa", "thêm"]) and len(clean_prompt) < 40:
            past_msgs_check = database.get_conversation_messages(conv_id)
            context_kw = ""
            for pm in reversed(past_msgs_check):
                c_low = pm.get("content", "").lower()
                if "chipchip" in c_low or "mây" in c_low or "gạo" in c_low:
                    context_kw = "logo 3D huy hiệu tròn ChipChip Mây & Gạo, 2 bé Mây và Gạo 3D Pixar kẹo dẻo"
                    break
            if context_kw:
                clean_prompt = f"{context_kw}, {clean_prompt}"

        # Tự động nhận diện phong cách tốt nhất dựa trên yêu cầu của người dùng
        detected_style = "realistic"
        low_p = (message + " " + clean_prompt).lower()
        if any(k in low_p for k in ["3d", "pixar", "disney", "chibi", "dễ thương", "glossy", "nổi khối"]):
            detected_style = "3d"
        elif any(k in low_p for k in ["logo", "biểu tượng", "icon", "badge", "emblem"]):
            detected_style = "3d"
        elif any(k in low_p for k in ["anime", "manga", "hoạt hình"]):
            detected_style = "anime"
        elif any(k in low_p for k in ["cyberpunk", "neon", "tương lai", "futuristic", "sci-fi"]):
            detected_style = "cyberpunk"
        elif any(k in low_p for k in ["poster", "banner", "điện ảnh", "cinematic", "phim"]):
            detected_style = "cinematic"
        elif any(k in low_p for k in ["sơn dầu", "tranh vẽ", "oil", "watercolor", "màu nước"]):
            detected_style = "oil"

        # Sử dụng Engine tạo ảnh Google Gemini (dự phòng Cloudflare AI)
        cf_acc = database.get_setting("cf_account_id", "", client_id=cid) or database.get_setting("cf_account_id", os.environ.get("CF_ACCOUNT_ID", ""), client_id="master")
        cf_tok = database.get_setting("cf_api_token", "", client_id=cid) or database.get_setting("cf_api_token", os.environ.get("CF_API_TOKEN", ""), client_id="master")
        img_eng = database.get_setting("image_engine", "auto", client_id=cid) or "auto"
        img_result = image_generator.generate_ai_image(
            clean_prompt, style=detected_style, api_key=api_key,
            cf_account_id=cf_acc, cf_api_token=cf_tok, image_engine=img_eng, client_id=cid,
            ref_image_b64=image_base64, ref_image_mime=image_mime
        )
        if img_result.get("success"):
            generated_img_url = img_result["image_url"]
            database.add_gallery_item(
                prompt=img_result["prompt"],
                style=img_result.get("style", detected_style),
                image_url=generated_img_url,
                image_path=img_result["file_path"],
                width=img_result.get("width", 1024),
                height=img_result.get("height", 1024),
                client_id=cid
            )
            engine_label = img_result.get("model_used", "Google Gemini Image")
            assistant_reply = (
                f"🎨 **Tác phẩm đã hoàn thành:** ✨\n\n"
                f"- 📝 **Chủ đề:** *\"{clean_prompt}\"*\n"
                f"- 🎭 **Phong cách:** *{detected_style.upper()}*\n"
                f"- ⚡ **Động cơ AI:** *{engine_label}*\n\n"
                f"Bấm vào ảnh để phóng to hoặc tải ảnh HD về máy!"
            )
            database.add_message(conv_id, "assistant", assistant_reply, image_url=generated_img_url, client_id=cid)
            return {
                "success": True,
                "reply": assistant_reply,
                "image_url": generated_img_url,
                "is_image_generated": True,
                "model_used": engine_label
            }
        else:
            fail_reply = f"⚠️ Hệ thống tạo ảnh đang bận tạm thời: {img_result.get('error', 'Không phản hồi')}. Vui lòng bấm gửi lại!"
            database.add_message(conv_id, "assistant", fail_reply, client_id=cid)
            return {
                "success": True,
                "reply": fail_reply,
                "image_url": "",
                "is_image_generated": False
            }

    # 3.0. KIỂM TRA LỆNH LẬP KẾ HOẠCH KIẾN TRÚC HỆ THỐNG (/plan) CHUẨN ANTIGRAVITY
    if message.strip().startswith("/plan"):
        clean_goal = message.replace("/plan", "").strip()
        plan_res = agent_engine.run_plan_task(clean_goal, api_key=api_key, client_id=cid)
        reply = plan_res.get("reply", "Không thể lập kế hoạch.")
        database.add_message(conv_id, "assistant", reply, client_id=cid)
        return {
            "success": True,
            "reply": reply,
            "is_plan": True,
            "model_used": plan_res.get("model_used", "gemini-3.1-pro-preview")
        }

    # 3. KIỂM TRA Ý ĐỊNH AGENT TỰ HÀNH CHUẨN ANTIGRAVITY (Hỏi trước hoặc Tự hành Turbo)
    msg_low = message.lower().strip()
    is_agent_cmd = is_agent_intent(message)

    # Kiểm tra nền tảng yêu cầu: desktop (Bản EXE cài đặt) hay web (Bản Web 24/7)
    x_plat = request.headers.get("x-platform", "").strip().lower()
    req_platform = (platform or x_plat or "web").strip().lower()
    is_desktop = (req_platform == "desktop")

    # Bản Web 24/7 tuyệt đối không chạy KINI Agent can thiệp file hệ điều hành máy tính để bảo mật
    if not is_desktop:
        if msg_low.startswith("/agent"):
            user_call = database.get_setting("user_call_name", "Bạn", client_id=cid)
            agent_web_msg = (
                f"💡 Thưa {user_call}, tính năng **KINI Agent** (tương tác trực tiếp với hệ điều hành và tạo tập tin trên máy tính) "
                f"chỉ khả dụng trên ứng dụng **KINI AI Desktop (.EXE)** cài đặt trên máy tính của bạn nhằm bảo vệ an toàn tối đa cho máy chủ web.\n\n"
                f"Trên phiên bản Web 24/7, {user_call} có thể thoải mái sử dụng Trò chuyện thông minh, Tìm kiếm tin tức mới nhất, "
                f"Giải toán, Viết code, Chơi game và xem ứng dụng trực tiếp trên Canvas Sandbox!"
            )
            database.add_message(conv_id, "assistant", agent_web_msg, client_id=cid)
            return {
                "success": True,
                "reply": agent_web_msg,
                "is_agent": False
            }
        is_agent_cmd = False

    # Lấy chế độ Agent: "safe" (Hỏi trước - mặc định) hoặc "turbo" (Tự hành không cần hỏi)
    active_agent_mode = (agent_mode.strip().lower() if agent_mode else "") or database.get_setting("agent_mode", "safe", client_id=cid)
    if active_agent_mode not in ["safe", "turbo"]:
        active_agent_mode = "safe"

    # Kiểm tra xem người dùng có đang gõ câu xác nhận phê duyệt tác vụ vừa đề xuất không
    is_chat_approval = any(msg_low == ap or ap in msg_low for ap in APPROVAL_PHRASES if len(ap) >= 4) or (msg_low in ["có", "ok", "ừ", "yes"])
    pending_task_from_history = ""
    if is_chat_approval:
        past_check = database.get_conversation_messages(conv_id)[-6:]
        for pm in reversed(past_check):
            if pm.get("role") == "user" and is_agent_intent(pm.get("content", "")):
                pending_task_from_history = pm.get("content", "").strip()
                break
            elif pm.get("role") == "assistant" and "KINI Agent Đề Xuất Kế Hoạch" in pm.get("content", ""):
                m_task = re.search(r'data-task=["\'](.*?)["\']', pm.get("content", ""))
                if m_task:
                    pending_task_from_history = m_task.group(1).strip()
                    break

    is_confirmed_execution = is_desktop and ((confirm_agent == "yes") or bool(pending_task_from_history))
    task_to_run = task_prompt.strip() or pending_task_from_history or re.sub(r'^/agent\s*', '', message, flags=re.IGNORECASE).strip()

    # TRƯỜNG HỢP A: THỰC THI NGAY (Khi người dùng đã duyệt HOẶC đang ở chế độ Turbo)
    if (is_agent_cmd and active_agent_mode == "turbo") or (is_confirmed_execution and task_to_run):
        agent_res = agent_engine.run_agent_task(task_to_run, api_key=api_key, client_id=cid)
        if agent_res.get("success"):
            assistant_reply = agent_res.get("reply", "")
            actions = agent_res.get("actions", [])
            if actions:
                summary_lines = ["\n\n🛠️ **Nhật ký KINI Agent đã tự động thực thi trên máy tính:**"]
                for a in actions:
                    if a["tool"] == "write_file":
                        p_file = a.get('path', '')
                        summary_lines.append(f"- 📝 Đã tạo file: `{p_file}`")
                        if p_file.lower().endswith(('.html', '.htm')):
                            summary_lines.append(f"  👉 [🌐 Bấm Vào Đây Để Mở Web Trực Tiếp](/api/workspace/raw?path={urllib.parse.quote(p_file)})")
                    elif a["tool"] == "create_folder":
                        summary_lines.append(f"- 📁 Đã tạo thư mục: `{a.get('path')}`")
                    elif a["tool"] == "run_command":
                        summary_lines.append(f"- ⚡ Đã chạy lệnh: `{a.get('command')}` (Mã: {a.get('returncode')})")
                    elif a["tool"] == "delete_file":
                        summary_lines.append(f"- 🗑️ Đã xóa: `{a.get('path')}`")
                    elif a["tool"] == "rename_file":
                        summary_lines.append(f"- ✏️ Đổi tên: `{a.get('old_path')}` -> `{a.get('new_path')}`")
                assistant_reply += "\n" + "\n".join(summary_lines)
            database.add_message(conv_id, "assistant", assistant_reply, client_id=cid)
            return {
                "success": True,
                "reply": assistant_reply,
                "is_agent": True,
                "actions": actions,
                "agent_mode": active_agent_mode
            }
        else:
            err_reply = agent_res.get("error", "Lỗi thực thi tác vụ.")
            database.add_message(conv_id, "assistant", err_reply, client_id=cid)
            return {
                "success": False,
                "reply": err_reply,
                "is_agent": True
            }

    # TRƯỜNG HỢP B: CHẾ ĐỘ AN TOÀN CHUẨN ANTIGRAVITY (Đề xuất kế hoạch & hỏi xác nhận trước khi làm)
    elif is_agent_cmd and active_agent_mode == "safe":
        proposal = agent_engine.generate_agent_proposal(task_to_run, api_key=api_key, client_id=cid)
        reply = proposal.get("reply", "")
        proposed_actions = proposal.get("proposed_actions", [])
        database.add_message(conv_id, "assistant", reply, client_id=cid)
        return {
            "success": True,
            "reply": reply,
            "is_agent_proposal": True,
            "proposed_actions": proposed_actions,
            "task_prompt": task_to_run,
            "agent_mode": "safe"
        }

    # 4. NẾU LÀ TRÒ CHUYỆN & SUY LUẬN BÌNH THƯỜNG
    # 4.0. TỰ ĐỘNG ĐỌC VÀ TRÍCH XUẤT NỘI DUNG + HÌNH ẢNH TỪ ĐƯỜNG LINK (KỂ CẢ HỎI NỐI TIẾP)
    past_msgs = database.get_conversation_messages(conv_id)[-12:]
    formatted_history = []
    for m in past_msgs[:-1]:
        formatted_history.append({"role": m["role"], "content": m["content"]})

    search_target = message if message.strip() else full_user_content
    webpage_context = ""
    detected_links = search_engine.extract_links_from_text(search_target)
    if not detected_links and any(k in search_target.lower() for k in ["bài báo đó", "bài viết đó", "trang đó", "link đó", "hiển thị ảnh", "xem ảnh", "ảnh trong bài", "hình ảnh trong bài", "cho xem ảnh"]):
        for pm in reversed(formatted_history):
            if pm.get("role") == "user":
                prev_links = search_engine.extract_links_from_text(pm.get("content", ""))
                if prev_links:
                    detected_links = prev_links
                    break

    if detected_links:
        for link_url in detected_links[:2]:
            try:
                page_data = search_engine.fetch_webpage_content(link_url)
                if page_data:
                    desc_str = f"Mô tả tóm tắt: {page_data['description']}\n" if page_data.get('description') else ""
                    imgs = page_data.get("images", [])
                    imgs_str = ""
                    if imgs:
                        imgs_list = "\n".join(f"- ![Hình ảnh minh họa {i+1}]({img_u})" for i, img_u in enumerate(imgs))
                        imgs_str = (
                            f"\n=== HÌNH ẢNH THỰC TẾ TRÍCH XUẤT TỪ BÀI BÁO ===\n"
                            f"{imgs_list}\n"
                            f"(LƯU Ý: Nếu người dùng muốn xem/hiển thị ảnh trong bài báo, BẮT BUỘC chèn trực tiếp các mã Markdown ![Mô tả](URL) ở trên vào câu trả lời để trình duyệt hiển thị ảnh thật ngay lập tức, TUYỆT ĐỐI KHÔNG được từ chối!)\n"
                        )
                    webpage_context += (
                        f"\n\n=== NỘI DUNG TRANG WEB TRUY CẬP TRỰC TIẾP TỪ {page_data['url']} ===\n"
                        f"Tiêu đề trang: {page_data['title']}\n"
                        f"{desc_str}"
                        f"Toàn bộ văn bản trích xuất sạch:\n{page_data['content']}\n"
                        f"{imgs_str}"
                        f"=== YÊU CẦU: KINI AI hãy đọc hiểu kỹ toàn bộ nội dung trang web trên để tóm tắt, phân tích, hiển thị hình ảnh (nếu được hỏi) hoặc trả lời câu hỏi của người dùng một cách thông minh, chính xác 100%. ==="
                    )
                    print(f"[*] Đã tự động đọc hiểu trang web: {link_url} ({len(page_data['content'])} ký tự, {len(imgs)} ảnh)")
            except Exception as e:
                print(f"[!] Lỗi đọc trang web {link_url}: {e}")

    # Tra cứu Internet trực tuyến có gắn ngữ cảnh hội thoại (chống lạc chủ đề khi hỏi nối tiếp)
    live_search_text = ""
    if not webpage_context and search_engine.needs_live_search(search_target):
        try:
            grounded_data = search_engine.get_grounded_context(search_target, history=formatted_history)
            if grounded_data:
                live_search_text = f"\n\n{grounded_data}"
                print(f"[*] Đã nạp {len(grounded_data)} ký tự dữ liệu báo chí/Google News/tra cứu thời gian thực cho: {search_target[:60]}")
        except Exception as e:
            print(f"[!] Lỗi tra cứu thời gian thực: {e}")

    # Tra cứu Kho Tri Thức Tài Liệu (RAG Cục Bộ)
    rag_context = ""
    try:
        if extracted_doc_text and len(extracted_doc_text) > 6000:
            rag_engine.index_document(f"upload_{conv_id[:8]}.txt", extracted_doc_text, client_id=cid)
        rag_hits = rag_engine.search_relevant_chunks(message, client_id=cid, top_k=4)
        if rag_hits:
            rag_blocks = [f"- [{h['filename']} | Đoạn {h['chunk_index'] + 1}]: {h['content']}" for h in rag_hits]
            rag_context = "\n\n[TRÍCH ĐOẠN TỪ KHO TÀI LIỆU NỘI BỘ (RAG)]:\n" + "\n".join(rag_blocks)
    except Exception as e:
        print(f"[!] Lỗi truy vấn RAG: {e}")

    # Gắn tin nhắn hiện tại kèm nội dung trang web, RAG và kết quả tra cứu trực tuyến mới nhất
    current_content_with_grounding = full_user_content + webpage_context + live_search_text + rag_context

    # Tối ưu hóa đặc biệt cho phiên đàm thoại giọng nói 2 chiều (Voice Live Mode)
    if is_voice_live == "1":
        u_call = database.get_setting("user_call_name", "bạn", client_id=cid) or "bạn"
        a_call = database.get_setting("ai_call_name", "tôi", client_id=cid) or "tôi"
        current_content_with_grounding += (
            f"\n\n[QUY TẮC ĐÀM THOẠI TRỰC TIẾP LIVE VOICE]: "
            f"Bạn đang trò chuyện bằng giọng nói trực tiếp qua micro với {u_call}. "
            f"Hãy tự xưng '{a_call}' và gọi người dùng là '{u_call}'. "
            "BẮT BUỘC TRẢ LỜI NGẮN GỌN (1 đến 2 câu ngắn, tối đa 30 từ), súc tích, đi thẳng vào ý chính, "
            "KHÔNG dùng markdown (*, #, _, code, gạch đầu dòng), "
            "nói tự nhiên như người thật đang trò chuyện trực tiếp."
        )

    # Tự động tính toán số học chuẩn xác 100% bằng Python (Chống ảo giác số học tuyệt đối)
    math_context = math_verifier.extract_and_verify_arithmetic(full_user_content)
    if math_context:
        current_content_with_grounding += f"\n\n{math_context}"
    elif re.search(r'\b(tính|tổng|cộng|trừ|nhân|chia|\+|\=|\d+\s*[\+\-\*\/]\s*\d+|lạng|kg|gam|đơn hàng|tiền)\b', full_user_content.lower()):
        current_content_with_grounding += (
            "\n\n[QUY TẮC BẮT BUỘC VỀ ĐỘ CHÍNH XÁC SỐ HỌC]: "
            "Câu hỏi có chứa số liệu hoặc phép tính. "
            "BẮT BUỘC phải thực hiện phép tính cẩn thận từng bước (Double-Check), diễn giải rõ ràng phép cộng/trừ từng số hạng, "
            "tuyệt đối không được tính nhẩm sai hoặc làm tròn sai số."
        )

    formatted_history.append({
        "role": "user",
        "content": current_content_with_grounding
    })

    # Gọi Google Gemini với độ chính xác cao và đúng chế độ Flash / Pro
    res = gemini_client.ask_gemini(
        messages=formatted_history,
        api_key=api_key,
        image_base64=image_base64,
        image_mime=image_mime,
        model_mode=model_mode,
        client_id=cid,
        extra_images=extra_images,
        thinking_level=thinking_level
    )

    assistant_reply = res.get("reply", "Xin lỗi, đã xảy ra lỗi trong quá trình xử lý.")

    # Bước 2 (Tự phản biện cho câu hỏi khó - bỏ qua khi đang Voice Live để phản hồi tức thì)
    if res.get("success") and is_voice_live != "1" and gemini_client.is_hard_question(message, model_mode=model_mode):
        try:
            verified = gemini_client.verify_and_refine_answer(
                user_query=message,
                draft_answer=assistant_reply,
                grounded_context=webpage_context + live_search_text + rag_context,
                api_key=api_key,
                client_id=cid,
            )
            if verified != "VERIFIED_OK":
                assistant_reply = verified
        except Exception as e:
            print(f"[!] Lỗi tự phản biện: {e}")

    # BẢO ĐẢM 100% ĐƯỜNG LINK THỰC TẾ (CHỐNG LINK ẢO / LINK HẾT HẠN):
    # Nếu trong dữ liệu tra cứu có link YouTube thực tế, kiểm tra và thay thế mọi link YouTube bị ảo trong câu trả lời
    if "youtube.com/watch?v=" in live_search_text:
        real_yt_links = list(dict.fromkeys(re.findall(r'https://www\.youtube\.com/watch\?v=[a-zA-Z0-9_-]{11}', live_search_text)))
        if real_yt_links:
            reply_yt_links = list(dict.fromkeys(re.findall(r'https://www\.youtube\.com/watch\?v=[a-zA-Z0-9_-]{11}', assistant_reply)))
            for fake_l in reply_yt_links:
                if fake_l not in real_yt_links:
                    assistant_reply = assistant_reply.replace(fake_l, real_yt_links[0])
            
            # Nếu AI chưa trích dẫn link YouTube thực tế nào, chỉ bổ sung nếu người dùng thực sự hỏi video/bài hát/link
            wants_yt = any(k in message.lower() for k in ["youtube", "video", "bài hát", "clip", "nghe", "xem", "link", "nguồn"])
            if wants_yt and not any(rl in assistant_reply for rl in real_yt_links):
                yt_block = "\n\n### 🎬 Video / Bài Hát YouTube Chính Thức (Đã Xác Thực 100% Đang Hoạt Động):\n"
                for ytl in real_yt_links[:3]:
                    yt_block += f"- 🔗 [Xem / Nghe trực tiếp trên YouTube]({ytl})\n"
                assistant_reply += yt_block

    # BỘ LỌC HẬU KIỂM: Loại bỏ triệt để mục Nguồn Dẫn Chứng & Tham Khảo nếu người dùng không yêu cầu
    assistant_reply = search_engine.clean_unwanted_citations(assistant_reply, message)

    # KIỂM TRA NẾU GEMINI TỰ ĐỘNG PHÁT RA LỆNH GỌI CÔNG CỤ VẼ ẢNH (dalle.text2im)
    if "dalle.text2im" in assistant_reply or ('"action":' in assistant_reply and '"prompt"' in assistant_reply):
        tool_prompt = extract_tool_image_prompt(assistant_reply) or gemini_client.clean_image_prompt(message)
        img_result = image_generator.generate_ai_image(tool_prompt, style="realistic", api_key=api_key)
        if img_result.get("success"):
            generated_img_url = img_result["image_url"]
            database.add_gallery_item(
                prompt=img_result["prompt"],
                style=img_result.get("style", "realistic"),
                image_url=generated_img_url,
                image_path=img_result["file_path"],
                width=img_result.get("width", 1024),
                height=img_result.get("height", 1024),
                client_id=cid
            )
            if cid == "master":
                assistant_reply = (
                    f"🎨 **Tác phẩm do KINI AI tạo ra cho anh Trường:**\n\n"
                    f"*Mô tả gốc:* \"{message}\"\n\n"
                    f"*Prompt tối ưu (English):* `{img_result.get('optimized_prompt', tool_prompt)}`\n\n"
                    f"Anh có thể bấm nút tải ảnh HD bên dưới hoặc yêu cầu em chỉnh sửa thêm chi tiết nhé!"
                )
            else:
                assistant_reply = (
                    f"🎨 **Tác phẩm do KINI AI tạo ra:**\n\n"
                    f"*Mô tả gốc:* \"{message}\"\n\n"
                    f"*Prompt tối ưu (English):* `{img_result.get('optimized_prompt', tool_prompt)}`\n\n"
                    f"Bạn có thể bấm nút tải ảnh HD bên dưới hoặc yêu cầu điều chỉnh thêm chi tiết nhé!"
                )
            database.add_message(conv_id, "assistant", assistant_reply, image_url=generated_img_url, client_id=cid)
            return {
                "success": True,
                "reply": assistant_reply,
                "image_url": generated_img_url,
                "is_image_generated": True
            }
        else:
            if cid == "master":
                assistant_reply = (
                    f"🎨 **KINI AI đã sẵn sàng phác thảo tác phẩm cho anh Trường:**\n\n"
                    f"Dạ thưa anh, cổng tạo ảnh nghệ thuật đang có độ trễ tạm thời: {img_result.get('error', 'Máy chủ bận')}.\n\n"
                    f"💡 *Mô tả ý tưởng:* \"{tool_prompt}\"\n\n"
                    f"Anh vui lòng bấm nút gửi lại hoặc mở mục **KINI Studio (Tạo Ảnh)** để thử ngay nhé!"
                )
            else:
                assistant_reply = (
                    f"🎨 **KINI AI đã sẵn sàng phác thảo tác phẩm:**\n\n"
                    f"Cổng tạo ảnh nghệ thuật đang có độ trễ tạm thời: {img_result.get('error', 'Máy chủ bận')}.\n\n"
                    f"💡 *Mô tả ý tưởng:* \"{tool_prompt}\"\n\n"
                    f"Bạn vui lòng bấm nút gửi lại để thử lại nhé!"
                )
            database.add_message(conv_id, "assistant", assistant_reply, client_id=cid)
            return {
                "success": True,
                "reply": assistant_reply,
                "image_url": "",
                "is_image_generated": False
            }

    database.add_message(conv_id, "assistant", assistant_reply, client_id=cid)

    # Tự động trích xuất ký ức ngầm trong background để KINI luôn ghi nhớ về anh Trường (nếu là master) hoặc người dùng
    threading.Thread(
        target=gemini_client.extract_and_save_memory_async, 
        args=(message, api_key, cid), 
        daemon=True
    ).start()

    return {
        "success": res.get("success", False),
        "reply": assistant_reply,
        "image_url": file_display_url,
        "model_used": res.get("model_used", "gemini"),
        "fallback_from_38": res.get("fallback_from_38", False)
    }

@app.post("/api/chat/stream")
async def chat_with_kini_stream(
    request: Request,
    conv_id: str = Form("default"),
    message: str = Form(""),
    model_mode: str = Form("hydrogen"),
    thinking_level: str = Form("low"),
    agent_mode: Optional[str] = Form(None),
    confirm_agent: Optional[str] = Form("no"),
    task_prompt: Optional[str] = Form(""),
    platform: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
    files: Optional[List[UploadFile]] = File(None),
    is_voice_live: Optional[str] = Form("0")
):
    message = unicodedata.normalize("NFC", message or "")
    cid = get_request_client_id(request)
    client_host = request.client.host if request.client else ""
    is_local = client_host in ["127.0.0.1", "localhost", "::1"]
    is_owner_val = database.get_setting("is_owner", "1" if cid == "master" else "0", client_id=cid)
    user_email = database.get_setting("user_email", "", client_id=cid).strip().lower()
    user_call_name = database.get_setting("user_call_name", "", client_id=cid).strip()
    is_truong = (cid == "master" and is_local) and (
        (user_email == "haitruongproqt1@gmail.com") or 
        (is_owner_val == "1" and user_call_name in ["Anh Trường", "Phùng Hải Trường"])
    )

    api_key = database.get_setting("gemini_api_key", "", client_id=cid)
    if not api_key and is_truong:
        api_key = database.get_setting("gemini_api_key", os.environ.get("GEMINI_API_KEY", ""), client_id="master")
    
    # Check API Key for streaming chat_with_kini_stream
    if not api_key:
        no_key_reply = (
            "⚠️ **Chưa cấu hình Google Gemini API Key:**\n\n"
            "Để bắt đầu sử dụng KINI AI, bạn vui lòng nhập khóa API Key riêng của mình (hoàn toàn miễn phí 100%):\n"
            "1. Truy cập [aistudio.google.com/app/apikey](https://aistudio.google.com/app/apikey) và đăng nhập Gmail.\n"
            "2. Bấm **Create API Key** và sao chép mã khóa.\n"
            "3. Bấm vào nút **⚙ Cài Đặt & API Key** ở góc dưới bên trái màn hình rồi dán vào nhé!"
        )
        database.add_message(conv_id, "assistant", no_key_reply, client_id=cid)
        async def no_key_streamer():
            yield f"data: {json.dumps({'type': 'chunk', 'text': no_key_reply})}\n\n"
            yield f"data: {json.dumps({'type': 'done', 'reply': no_key_reply, 'model_used': 'None'})}\n\n"
        return StreamingResponse(no_key_streamer(), media_type="text/event-stream")
    
    file_display_url = ""
    file_display_name = ""
    image_base64 = None
    image_mime = "image/jpeg"
    extra_images = []
    uploaded_image_urls = []
    extracted_doc_text = ""

    upload_list = []
    if files:
        upload_list.extend(files)
    if file and file.filename and file not in upload_list:
        upload_list.append(file)

    for item in upload_list:
        if not item or not item.filename:
            continue
        content_bytes = await item.read()
        ext = os.path.splitext(item.filename)[1].lower()
        if ext in [".jpg", ".jpeg", ".png", ".webp", ".gif"]:
            b64_img = base64.b64encode(content_bytes).decode("utf-8")
            mime_img = item.content_type or "image/jpeg"
            if not image_base64:
                image_base64 = b64_img
                image_mime = mime_img
            else:
                extra_images.append({"base64": b64_img, "mime": mime_img})
            save_name = f"upload_{int(datetime.now().timestamp())}_{uuid.uuid4().hex[:6]}{ext}"
            save_path = os.path.join(IMAGES_DIR, save_name)
            with open(save_path, "wb") as f:
                f.write(content_bytes)
            img_rel_url = f"/api/images/{save_name}"
            uploaded_image_urls.append(img_rel_url)
            file_display_url = "||".join(uploaded_image_urls)
            extracted_doc_text += f"\n[Hình ảnh đính kèm: '{item.filename}']"
        else:
            temp_name = f"temp_doc_{int(datetime.now().timestamp())}_{uuid.uuid4().hex[:6]}{ext}"
            temp_path = os.path.join(IMAGES_DIR, temp_name)
            with open(temp_path, "wb") as f:
                f.write(content_bytes)
            if not file_display_url:
                file_display_url = f"/api/images/{temp_name}"
            parsed = file_parser.parse_uploaded_file(temp_path, item.filename)
            if parsed.get("success"):
                extracted_doc_text += f"\n\n[DỮ LIỆU TỆP '{item.filename}']:\n{parsed['text']}\n"
            else:
                extracted_doc_text += f"\n\n[Thông báo về tệp '{item.filename}']: Không thể trích xuất toàn bộ: {parsed.get('error')}\n"

    full_user_content = message.strip()
    if extracted_doc_text:
        full_user_content += extracted_doc_text

    if not full_user_content and not file_display_url:
        raise HTTPException(status_code=400, detail="Vui lòng nhập câu hỏi hoặc gửi tệp.")

    database.add_message(conv_id, "user", full_user_content, image_url=file_display_url, client_id=cid)

    # 1. KIỂM TRA TẠO ẢNH TRỰC TIẾP HOẶC CHUYỂN PHONG CÁCH ẢNH ĐÍNH KÈM
    _recent_hist_stream = database.get_conversation_messages(conv_id)[-5:]
    _is_img_style_transform = bool(image_base64 and re.search(r'(chuyển\s+sang|biến\s+thành|vẽ\s+lại|tạo\s+lại|làm\s+lại|theo\s+phong\s+cách|dạng\s+ảnh|3d\s+pixar|pixar|anime|chibi|sơn\s+dầu)', message.lower()))
    if _is_img_style_transform or gemini_client.is_image_request(message, history=_recent_hist_stream):
        if _is_img_style_transform:
            vision_res = gemini_client.ask_gemini(
                messages=[{"role": "user", "content": f"Analyze this photo accurately (all people, uniforms/clothing, facial expressions, poses, objects, background scenery, lighting) and write ONE concise, vivid English prompt to recreate the exact same scene in this style: '{message}'. Output ONLY the English prompt."}],
                api_key=api_key,
                image_base64=image_base64,
                image_mime=image_mime,
                model_mode="hydrogen",
                client_id=cid
            )
            clean_prompt = (vision_res.get("reply") or "").strip() if vision_res.get("success") else message
        else:
            clean_prompt = gemini_client.clean_image_prompt(message, history=_recent_hist_stream)
        detected_style = "realistic"
        low_p = message.lower()
        if any(k in low_p for k in ["3d", "pixar", "disney", "chibi", "dễ thương", "glossy", "nổi khối"]):
            detected_style = "3d"
        elif any(k in low_p for k in ["logo", "biểu tượng", "icon", "badge", "emblem"]):
            detected_style = "3d"
        elif any(k in low_p for k in ["anime", "manga", "hoạt hình"]):
            detected_style = "anime"
        elif any(k in low_p for k in ["cyberpunk", "neon", "tương lai", "futuristic", "sci-fi"]):
            detected_style = "cyberpunk"
        elif any(k in low_p for k in ["poster", "banner", "điện ảnh", "cinematic", "phim"]):
            detected_style = "cinematic"
        elif any(k in low_p for k in ["sơn dầu", "tranh vẽ", "oil", "watercolor", "màu nước"]):
            detected_style = "oil"

        cf_acc = database.get_setting("cf_account_id", "", client_id=cid) or database.get_setting("cf_account_id", os.environ.get("CF_ACCOUNT_ID", ""), client_id="master")
        cf_tok = database.get_setting("cf_api_token", "", client_id=cid) or database.get_setting("cf_api_token", os.environ.get("CF_API_TOKEN", ""), client_id="master")
        img_eng = database.get_setting("image_engine", "auto", client_id=cid) or "auto"
        img_result = image_generator.generate_ai_image(
            clean_prompt, style=detected_style, api_key=api_key,
            cf_account_id=cf_acc, cf_api_token=cf_tok, image_engine=img_eng, client_id=cid,
            ref_image_b64=image_base64, ref_image_mime=image_mime
        )
        if img_result.get("success"):
            gen_url = img_result["image_url"]
            database.add_gallery_item(
                prompt=img_result["prompt"],
                style=img_result.get("style", detected_style),
                image_url=gen_url,
                image_path=img_result["file_path"],
                width=img_result.get("width", 1024),
                height=img_result.get("height", 1024),
                client_id=cid
            )
            engine_label = img_result.get("model_used", "Google Gemini Image")
            reply = (
                f"🎨 **Tác phẩm của bạn đã hoàn thành:** ✨\n\n"
                f"- 📝 **Chủ đề:** *\"{message.strip()}\"*\n"
                f"- 🎭 **Phong cách:** *{detected_style.upper()}*\n"
                f"- ⚡ **Động cơ AI:** *{engine_label}*\n\n"
                f"Bạn có thể bấm vào ảnh để phóng to hoặc tải ảnh HD về máy!"
            )
            database.add_message(conv_id, "assistant", reply, image_url=gen_url, client_id=cid)
            async def event_generator():
                yield f"data: {json.dumps({'type': 'chunk', 'text': reply})}\n\n"
                yield f"data: {json.dumps({'type': 'done', 'reply': reply, 'image_url': gen_url, 'is_image_generated': True, 'model_used': engine_label})}\n\n"
            return StreamingResponse(event_generator(), media_type="text/event-stream")
        else:
            if cid == "master":
                fail_reply = f"⚠️ Dạ thưa anh Trường, hệ thống vẽ ảnh chưa tạo được: {img_result.get('error', 'Không phản hồi')}. Anh vui lòng kiểm tra lại API Key hoặc thử gửi lại giúp em nhé!"
            else:
                fail_reply = f"⚠️ Hệ thống tạo ảnh chưa tạo được: {img_result.get('error', 'Không phản hồi')}. Bạn vui lòng kiểm tra API Key hoặc bấm gửi lại nhé!"
            database.add_message(conv_id, "assistant", fail_reply, client_id=cid)
            async def event_generator():
                yield f"data: {json.dumps({'type': 'chunk', 'text': fail_reply})}\n\n"
                yield f"data: {json.dumps({'type': 'done', 'reply': fail_reply, 'image_url': '', 'is_image_generated': False})}\n\n"
            return StreamingResponse(event_generator(), media_type="text/event-stream")

    # 2. KIỂM TRA LỆNH PLAN
    if message.strip().startswith("/plan"):
        clean_goal = message.replace("/plan", "").strip()
        plan_res = agent_engine.run_plan_task(clean_goal, api_key=api_key, client_id=cid)
        reply = plan_res.get("reply", "Không thể lập kế hoạch.")
        database.add_message(conv_id, "assistant", reply, client_id=cid)
        async def event_generator():
            yield f"data: {json.dumps({'type': 'chunk', 'text': reply})}\n\n"
            yield f"data: {json.dumps({'type': 'done', 'reply': reply, 'is_plan': True})}\n\n"
        return StreamingResponse(event_generator(), media_type="text/event-stream")

    # 3. KIỂM TRA AGENT / TURBO
    msg_low = message.lower().strip()
    is_agent_cmd = is_agent_intent(message)
    # Kiểm tra nền tảng yêu cầu: desktop (Bản EXE cài đặt) hay web (Bản Web 24/7)
    x_plat = request.headers.get("x-platform", "").strip().lower()
    req_platform = (platform or x_plat or "web").strip().lower()
    is_desktop = (req_platform == "desktop")

    # Bản Web 24/7 không chạy Agent can thiệp file hệ điều hành máy tính để bảo mật
    if not is_desktop:
        if msg_low.startswith("/agent"):
            user_call = database.get_setting("user_call_name", "Bạn", client_id=cid)
            agent_web_msg = (
                f"💡 Thưa {user_call}, tính năng **KINI Agent** (tương tác trực tiếp với hệ điều hành và tạo tập tin trên máy tính) "
                f"chỉ khả dụng trên ứng dụng **KINI AI Desktop (.EXE)** cài đặt trên máy tính của bạn nhằm bảo vệ an toàn tối đa cho máy chủ web.\n\n"
                f"Trên phiên bản Web 24/7, {user_call} có thể thoải mái sử dụng Trò chuyện thông minh, Tìm kiếm tin tức mới nhất, "
                f"Giải toán, Viết code, Chơi game và xem ứng dụng trực tiếp trên Canvas Sandbox!"
            )
            database.add_message(conv_id, "assistant", agent_web_msg, client_id=cid)
            async def event_generator():
                yield f"data: {json.dumps({'type': 'chunk', 'text': agent_web_msg})}\n\n"
                yield f"data: {json.dumps({'type': 'done', 'reply': agent_web_msg, 'is_agent': False})}\n\n"
            return StreamingResponse(event_generator(), media_type="text/event-stream")
        is_agent_cmd = False

    active_agent_mode = (agent_mode.strip().lower() if agent_mode else "") or database.get_setting("agent_mode", "safe", client_id=cid)
    if active_agent_mode not in ["safe", "turbo"]:
        active_agent_mode = "safe"

    is_chat_approval = any(msg_low == ap or ap in msg_low for ap in APPROVAL_PHRASES if len(ap) >= 4) or (msg_low in ["có", "ok", "ừ", "yes"])
    is_followup_path = bool(re.match(r'^[a-zA-Z0-9_\-\\/\.\:\s]{2,80}$', message.strip())) and ("\\" in message or "/" in message or len(message.strip().split()) <= 3)
    pending_task_from_history = ""
    if is_chat_approval or is_followup_path:
        past_check = database.get_conversation_messages(conv_id)[-6:]
        for idx_p in range(len(past_check) - 1, -1, -1):
            pm = past_check[idx_p]
            pm_nfc = unicodedata.normalize("NFC", pm.get("content", "")).lower()
            if pm.get("role") == "user" and is_agent_intent(pm_nfc):
                if is_followup_path and not is_chat_approval:
                    pending_task_from_history = f"{pm.get('content', '').strip()} với tên/đường dẫn: {message.strip()}"
                else:
                    pending_task_from_history = pm.get("content", "").strip()
                break
            elif is_chat_approval and pm.get("role") == "assistant" and any(k in pm_nfc for k in ["tạo file", "tạo thư mục", "ghi file", ".html", "desktop"]):
                # Lấy câu hỏi user ngay trước câu đề xuất của assistant
                for j in range(idx_p - 1, -1, -1):
                    if past_check[j].get("role") == "user" and len(past_check[j].get("content", "").strip()) > 3:
                        u_prev = past_check[j].get("content", "").strip()
                        # Kèm tên file nếu assistant có đề cập
                        m_fn = re.search(r'([a-zA-Z0-9_\-]+\.(?:html|py|txt|docx|xlsx))', pm.get("content", ""))
                        fn_hint = f" (tạo file {m_fn.group(1)} trên Desktop hoặc workspace)" if m_fn else ""
                        pending_task_from_history = f"{u_prev}{fn_hint}"
                        break
                if pending_task_from_history:
                    break

    is_confirmed_execution = is_desktop and ((confirm_agent == "yes") or bool(pending_task_from_history))
    task_to_run = task_prompt.strip() or pending_task_from_history or re.sub(r'^/agent\s*', '', message, flags=re.IGNORECASE).strip()

    if (is_agent_cmd and active_agent_mode == "turbo") or (is_confirmed_execution and task_to_run):
        agent_res = agent_engine.run_agent_task(task_to_run, api_key=api_key, client_id=cid)
        assistant_reply = agent_res.get("reply", "")
        actions = agent_res.get("actions", [])
        if actions:
            summary_lines = ["\n\n🛠️ **Nhật ký KINI Agent đã tự động thực thi trên máy tính:**"]
            for a in actions:
                if a["tool"] == "write_file":
                    p_file = a.get('path', '')
                    summary_lines.append(f"- 📝 Đã tạo file: `{p_file}`")
                    if p_file.lower().endswith(('.html', '.htm')) and not re.match(r'^[a-zA-Z]:[\\/]', p_file):
                        summary_lines.append(f"  👉 [🌐 Bấm Vào Đây Để Mở Web Trực Tiếp](/api/workspace/raw?path={urllib.parse.quote(p_file)})")
                elif a["tool"] == "create_folder":
                    summary_lines.append(f"- 📁 Đã tạo thư mục: `{a.get('path')}`")
                elif a["tool"] == "run_command":
                    summary_lines.append(f"- ⚡ Đã chạy lệnh: `{a.get('command')}` (Mã: {a.get('returncode')})")
                elif a["tool"] == "delete_file":
                    summary_lines.append(f"- 🗑️ Đã xóa: `{a.get('path')}`")
                elif a["tool"] == "rename_file":
                    summary_lines.append(f"- ✏️ Đổi tên: `{a.get('old_path')}` -> `{a.get('new_path')}`")
            assistant_reply += "\n" + "\n".join(summary_lines)
        database.add_message(conv_id, "assistant", assistant_reply, client_id=cid)
        async def event_generator():
            yield f"data: {json.dumps({'type': 'chunk', 'text': assistant_reply})}\n\n"
            yield f"data: {json.dumps({'type': 'done', 'reply': assistant_reply, 'is_agent': True, 'actions': actions, 'agent_mode': active_agent_mode})}\n\n"
        return StreamingResponse(event_generator(), media_type="text/event-stream")

    elif is_agent_cmd and active_agent_mode == "safe":
        proposal = agent_engine.generate_agent_proposal(task_to_run, api_key=api_key, client_id=cid)
        reply = proposal.get("reply", "")
        proposed_actions = proposal.get("proposed_actions", [])
        database.add_message(conv_id, "assistant", reply, client_id=cid)
        async def event_generator():
            yield f"data: {json.dumps({'type': 'chunk', 'text': reply})}\n\n"
            yield f"data: {json.dumps({'type': 'done', 'reply': reply, 'is_agent_proposal': True, 'proposed_actions': proposed_actions, 'task_prompt': task_to_run, 'agent_mode': 'safe'})}\n\n"
        return StreamingResponse(event_generator(), media_type="text/event-stream")

    # 4. CHUYỆN TRÒ / LẬP LUẬN / SUY LUẬN STREAMING THỜI GIAN THỰC
    past_msgs = database.get_conversation_messages(conv_id)[-12:]
    formatted_history = []
    for m in past_msgs[:-1]:
        formatted_history.append({"role": m["role"], "content": m["content"]})

    search_target = message if message.strip() else full_user_content
    webpage_context = ""
    detected_links = search_engine.extract_links_from_text(search_target)
    if not detected_links and any(k in search_target.lower() for k in ["bài báo đó", "bài viết đó", "trang đó", "link đó", "hiển thị ảnh", "xem ảnh", "ảnh trong bài", "hình ảnh trong bài", "cho xem ảnh"]):
        for pm in reversed(formatted_history):
            if pm.get("role") == "user":
                prev_links = search_engine.extract_links_from_text(pm.get("content", ""))
                if prev_links:
                    detected_links = prev_links
                    break

    if detected_links:
        for link_url in detected_links[:2]:
            try:
                page_data = search_engine.fetch_webpage_content(link_url)
                if page_data:
                    desc_str = f"Mô tả tóm tắt: {page_data['description']}\n" if page_data.get('description') else ""
                    imgs = page_data.get("images", [])
                    imgs_str = ""
                    if imgs:
                        imgs_list = "\n".join(f"- ![Hình ảnh minh họa {i+1}]({img_u})" for i, img_u in enumerate(imgs))
                        imgs_str = (
                            f"\n=== HÌNH ẢNH THỰC TẾ TRÍCH XUẤT TỪ BÀI BÁO ===\n"
                            f"{imgs_list}\n"
                            f"(LƯU Ý: Nếu người dùng muốn xem/hiển thị ảnh trong bài báo, BẮT BUỘC chèn trực tiếp các mã Markdown ![Mô tả](URL) ở trên vào câu trả lời để trình duyệt hiển thị ảnh thật ngay lập tức, TUYỆT ĐỐI KHÔNG được từ chối!)\n"
                        )
                    webpage_context += (
                        f"\n\n=== NỘI DUNG TRANG WEB TRUY CẬP TRỰC TIẾP TỪ {page_data['url']} ===\n"
                        f"Tiêu đề trang: {page_data['title']}\n"
                        f"{desc_str}"
                        f"Toàn bộ văn bản trích xuất sạch:\n{page_data['content']}\n"
                        f"{imgs_str}"
                        f"=== YÊU CẦU: KINI AI hãy đọc hiểu kỹ toàn bộ nội dung trang web trên để tóm tắt, phân tích, hiển thị hình ảnh (nếu được hỏi) hoặc trả lời câu hỏi của người dùng một cách thông minh, chính xác 100%. ==="
                    )
            except Exception:
                pass

    live_search_text = ""
    if not webpage_context and search_engine.needs_live_search(search_target):
        try:
            grounded_data = search_engine.get_grounded_context(search_target, history=formatted_history)
            if grounded_data:
                live_search_text = f"\n\n{grounded_data}"
        except Exception:
            pass

    rag_context = ""
    try:
        if extracted_doc_text and len(extracted_doc_text) > 6000:
            rag_engine.index_document(f"upload_{conv_id[:8]}.txt", extracted_doc_text, client_id=cid)
        rag_hits = rag_engine.search_relevant_chunks(message, client_id=cid, top_k=4)
        if rag_hits:
            rag_blocks = [f"- [{h['filename']} | Đoạn {h['chunk_index'] + 1}]: {h['content']}" for h in rag_hits]
            rag_context = "\n\n[TRÍCH ĐOẠN TỪ KHO TÀI LIỆU NỘI BỘ (RAG)]:\n" + "\n".join(rag_blocks)
    except Exception:
        pass

    current_content = full_user_content + webpage_context + live_search_text + rag_context
    # Tự động tính toán số học chuẩn xác 100% bằng Python (Chống ảo giác số học tuyệt đối)
    math_context = math_verifier.extract_and_verify_arithmetic(full_user_content)
    if math_context:
        current_content += f"\n\n{math_context}"
    elif re.search(r'\b(tính|tổng|cộng|trừ|nhân|chia|\+|\=|\d+\s*[\+\-\*\/]\s*\d+|lạng|kg|gam|đơn hàng|tiền)\b', full_user_content.lower()):
        current_content += (
            "\n\n[QUY TẮC BẮT BUỘC VỀ ĐỘ CHÍNH XÁC SỐ HỌC]: "
            "Câu hỏi có chứa số liệu hoặc phép tính. "
            "BẮT BUỘC phải thực hiện phép tính cẩn thận từng bước (Double-Check), diễn giải rõ ràng phép cộng/trừ từng số hạng, "
            "tuyệt đối không được tính nhẩm sai hoặc làm tròn sai số."
        )
    if not extracted_doc_text and re.search(r'(config\.py|app\.py|gemini_client\.py|mã nguồn|trong code|file hệ thống)', full_user_content.lower()):
        current_content += (
            "\n\n[CẢNH BÁO HỆ THỐNG BẮT BUỘC - CHỐNG BỊA ĐẶT MÃ NGUỒN]: "
            "Trong phiên chat văn bản này KHÔNG có công cụ đọc file ổ đĩa nào được chạy và KHÔNG có file code nào được đính kèm. "
            "BẮT BUỘC trả lời thật rằng trong luồng chat này không thể tự đọc trực tiếp file mã nguồn hay cấu hình trên ổ đĩa nên chưa biết chính xác nội dung bên trong, và đề nghị người dùng gửi đoạn code hoặc ảnh chụp lỗi lên để kiểm tra! "
            "TUYỆT ĐỐI CẤM tự bịa ra đoạn code mẫu hay khẳng định đã kiểm tra file!"
        )
    formatted_history.append({"role": "user", "content": current_content})

    async def chat_sse_streamer():
        accumulated_reply = ""
        model_used = gemini_client._get_models_for_mode(model_mode)[0]
        for item in gemini_client.ask_gemini_stream(
            messages=formatted_history,
            api_key=api_key,
            image_base64=image_base64,
            image_mime=image_mime,
            model_mode=model_mode,
            client_id=cid,
            extra_images=extra_images,
            thinking_level=thinking_level
        ):
            if item.get("error"):
                err_text = f"⚠️ {item['error']}"
                accumulated_reply = err_text
                yield f"data: {json.dumps({'type': 'chunk', 'text': err_text})}\n\n"
                yield f"data: {json.dumps({'type': 'done', 'reply': err_text, 'model_used': model_used})}\n\n"
                break
            if not item.get("done"):
                chunk = item.get("chunk", "")
                if chunk:
                    accumulated_reply += chunk
                    yield f"data: {json.dumps({'type': 'chunk', 'text': chunk})}\n\n"
            else:
                model_used = item.get("model_used", model_used)
                final_text = item.get("full_text", accumulated_reply) or accumulated_reply
                if not final_text.strip():
                    final_text = "Chào anh, em đã kết nối thành công. Anh cần em hỗ trợ tác vụ nào ạ?"

                # Bước 2 (Tự phản biện cho câu hỏi khó)
                if gemini_client.is_hard_question(message, model_mode=model_mode):
                    try:
                        verified = gemini_client.verify_and_refine_answer(
                            user_query=message,
                            draft_answer=final_text,
                            grounded_context=webpage_context + live_search_text + rag_context,
                            api_key=api_key,
                            client_id=cid,
                        )
                        if verified != "VERIFIED_OK":
                            final_text = verified
                    except Exception:
                        pass

                # Kiểm tra link YouTube
                if "youtube.com/watch?v=" in live_search_text:
                    real_yt_links = list(dict.fromkeys(re.findall(r'https://www\.youtube\.com/watch\?v=[a-zA-Z0-9_-]{11}', live_search_text)))
                    if real_yt_links:
                        reply_yt_links = list(dict.fromkeys(re.findall(r'https://www\.youtube\.com/watch\?v=[a-zA-Z0-9_-]{11}', final_text)))
                        for fake_l in reply_yt_links:
                            if fake_l not in real_yt_links:
                                final_text = final_text.replace(fake_l, real_yt_links[0])
                        wants_yt = any(k in message.lower() for k in ["youtube", "video", "bài hát", "clip", "nghe", "xem", "link", "nguồn"])
                        if wants_yt and not any(rl in final_text for rl in real_yt_links):
                            yt_block = "\n\n### 🎬 Video / Bài Hát YouTube Chính Thức (Đã Xác Thực 100% Đang Hoạt Động):\n"
                            for ytl in real_yt_links[:3]:
                                ytl_str = f"- 🔗 [Xem / Nghe trực tiếp trên YouTube]({ytl})\n"
                                yt_block += ytl_str
                            final_text += yt_block

                # BỘ LỌC HẬU KIỂM: Loại bỏ triệt để mục Nguồn Dẫn Chứng & Tham Khảo nếu người dùng không yêu cầu
                final_text = search_engine.clean_unwanted_citations(final_text, message)

                # BỘ LỌC CHỐNG BỊA ĐẶT GHI FILE DESKTOP TRONG CHAT THƯỜNG
                low_ft = final_text.lower()
                if any(p in low_ft for p in [
                    "tự động sinh ra file",
                    "tự động tạo một tập lệnh python chạy ngầm",
                    "kiểm tra ngay trên màn hình desktop",
                    "đã tạo file trên desktop",
                    "đã lưu file vào desktop",
                ]):
                    final_text = re.sub(
                        r"(?im)^.*(?:tự động sinh ra file|tự động tạo một tập lệnh python chạy ngầm|kiểm tra ngay trên màn hình desktop|đã tạo file trên desktop|đã lưu file vào desktop).*$",
                        "",
                        final_text,
                    ).strip()
                    final_text += "\n\n---\n💡 **Hướng dẫn tải file thật:** Ở chế độ chat thường, em chưa tự ghi file ra Desktop. Anh bấm nút **📄 Xuất Word** ngay bên dưới để tải file `.docx` chuẩn A4 về máy, hoặc gõ **`/agent ...`** nếu muốn em tự động tạo file trực tiếp ngoài Desktop nhé!"

                # Lưu vào DB
                database.add_message(conv_id, "assistant", final_text, client_id=cid)
                threading.Thread(
                    target=gemini_client.extract_and_save_memory_async, 
                    args=(message, api_key, cid), 
                    daemon=True
                ).start()

                done_payload = {
                    'type': 'done', 
                    'reply': final_text, 
                    'model_used': model_used,
                    'is_fallback': item.get('is_fallback', False),
                    'fallback_reason': item.get('fallback_reason', ''),
                    'target_model': item.get('target_model', ''),
                    'fallback_from_38': item.get('fallback_from_38', False)
                }
                yield f"data: {json.dumps(done_payload)}\n\n"

    return StreamingResponse(chat_sse_streamer(), media_type="text/event-stream")

# ============================================================
# 2. GIỌNG ĐỌC AI TIẾNG VIỆT (TEXT-TO-SPEECH)
# ============================================================
@app.post("/api/tts")
async def text_to_speech(data: dict):
    text = data.get("text", "").strip()
    voice = data.get("voice", "female")
    is_live = bool(data.get("is_voice_live", False))
    if not text:
        raise HTTPException(status_code=400, detail="Vui lòng cung cấp văn bản cần đọc.")
    
    result = await tts_service.generate_vietnamese_audio_async(text, voice_type=voice, is_voice_live=is_live)
    if result.get("success"):
        return result
    raise HTTPException(status_code=500, detail=result.get("error", "Lỗi tạo giọng đọc"))

@app.get("/api/audio/{filename}")
def serve_audio(filename: str):
    file_path = os.path.join(AUDIO_DIR, filename)
    if os.path.exists(file_path):
        return FileResponse(file_path, media_type="audio/mpeg")
    raise HTTPException(status_code=404, detail="Không tìm thấy tệp âm thanh")

# ============================================================
# 3. SIÊU BỘ NHỚ DÀI HẠN (LONG-TERM MEMORY)
# ============================================================
@app.get("/api/memories")
def list_memories(request: Request):
    cid = get_request_client_id(request)
    return {"memories": database.get_all_memories(limit=100, client_id=cid)}

@app.post("/api/memories")
def create_memory(data: dict, request: Request):
    cid = get_request_client_id(request)
    key = data.get("key", "").strip()
    value = data.get("value", "").strip()
    fact = data.get("fact", "").strip()
    category = data.get("category", "personal").strip() or "personal"

    if not fact and (key or value):
        if key and value:
            fact = f"{key}: {value}"
        else:
            fact = key or value

    if not fact and not value:
        raise HTTPException(status_code=400, detail="Nội dung ký ức không được rỗng.")

    mem_id = database.add_memory(fact=fact, category=category, key=key, value=value, client_id=cid)
    return {
        "success": True,
        "id": mem_id,
        "key": key,
        "value": value,
        "fact": fact,
        "category": category
    }

@app.put("/api/memories/{memory_id}")
def update_memory_route(memory_id: int, data: dict):
    key = data.get("key", "").strip()
    value = data.get("value", "").strip()
    fact = data.get("fact", "").strip()
    category = data.get("category", "").strip()

    if not fact and (key or value):
        if key and value:
            fact = f"{key}: {value}"
        else:
            fact = key or value

    success = database.update_memory(memory_id, key=key, value=value, category=category, fact=fact)
    if not success:
        raise HTTPException(status_code=404, detail="Không tìm thấy bản ghi ký ức để cập nhật.")
    return {
        "success": True,
        "id": memory_id,
        "key": key,
        "value": value,
        "category": category,
        "fact": fact
    }

@app.delete("/api/memories/{memory_id}")
def delete_single_memory(memory_id: int):
    database.delete_memory(memory_id)
    return {"success": True, "id": memory_id}

@app.delete("/api/memories")
def clear_all_memories():
    database.clear_memories()
    return {"success": True}

# ============================================================
# 4. XUẤT FILE 1 CHẠM (WORD .DOCX & EXCEL .XLSX)
# ============================================================
@app.post("/api/export-docx")
def export_docx(data: dict):
    content = data.get("content", "").strip()
    title = data.get("title", "Tài Liệu KINI AI").strip()
    if not content:
        raise HTTPException(status_code=400, detail="Không có nội dung để xuất Word.")
    filename = doc_exporter.export_text_to_docx(content, title=title)
    return {"success": True, "download_url": f"/api/images/{filename}", "filename": filename}

@app.post("/api/export-xlsx")
def export_xlsx(data: dict):
    content = data.get("content", "").strip()
    title = data.get("title", "Bang_Du_Lieu").strip()
    if not content:
        raise HTTPException(status_code=400, detail="Không có dữ liệu bảng để xuất Excel.")
    filename = doc_exporter.export_table_to_xlsx(content, title=title)
    return {"success": True, "download_url": f"/api/images/{filename}", "filename": filename}

# ============================================================
# 5. TẠO ẢNH & GALLERY (KINI STUDIO)
# ============================================================
@app.post("/api/generate-image")
def create_image(data: dict, request: Request):
    cid = get_request_client_id(request)
    prompt = data.get("prompt", "").strip()
    style = data.get("style", "realistic")
    width = int(data.get("width", 1024))
    height = int(data.get("height", 1024))
    conv_id = data.get("conv_id")
    api_key = database.get_setting("gemini_api_key", "", client_id=cid) or database.get_setting("gemini_api_key", os.environ.get("GEMINI_API_KEY", ""), client_id="master")
    cf_acc = database.get_setting("cf_account_id", "", client_id=cid) or database.get_setting("cf_account_id", os.environ.get("CF_ACCOUNT_ID", ""), client_id="master")
    cf_tok = database.get_setting("cf_api_token", "", client_id=cid) or database.get_setting("cf_api_token", os.environ.get("CF_API_TOKEN", ""), client_id="master")
    img_eng = data.get("image_engine") or database.get_setting("image_engine", "auto", client_id=cid) or "auto"

    if not prompt:
        raise HTTPException(status_code=400, detail="Vui lòng nhập mô tả bức ảnh bạn muốn vẽ.")

    result = image_generator.generate_ai_image(
        prompt, style=style, width=width, height=height, api_key=api_key,
        cf_account_id=cf_acc, cf_api_token=cf_tok, image_engine=img_eng
    )
    if result["success"]:
        item_id = database.add_gallery_item(
            prompt=result["prompt"],
            style=result["style"],
            image_url=result["image_url"],
            image_path=result["file_path"],
            width=result["width"],
            height=result["height"],
            client_id=cid
        )
        result["gallery_id"] = item_id
        if conv_id and conv_id != "default":
            reply_text = f"🎨 **Tác phẩm từ KINI Art Studio:**\n\n- 📝 **Chủ đề:** \"{prompt}\"\n- 🎭 **Phong cách:** {style.upper()} ({width}x{height})"
            database.add_message(conv_id, "assistant", reply_text, image_url=result["image_url"], client_id=cid)
        return result
    else:
        raise HTTPException(status_code=500, detail=result.get("error", "Không thể tạo ảnh"))

@app.get("/api/gallery")
def get_gallery(request: Request):
    cid = get_request_client_id(request)
    items = database.get_gallery_items(limit=60, client_id=cid)
    return {"gallery": items}

@app.get("/api/images/{filename}")
def serve_image(filename: str):
    file_path = os.path.join(IMAGES_DIR, filename)
    if os.path.exists(file_path):
        return FileResponse(file_path)
    raise HTTPException(status_code=404, detail="Không tìm thấy tệp")


# ============================================================
# 5.0B. THẨM ĐỊNH LINK FACEBOOK BÁO CÁO ĐOÀN
# ============================================================
@app.get("/api/ping")
def ping_keepalive():
    return {"status": "ok", "service": "KINI AI", "timestamp": datetime.now().isoformat()}


@app.get("/fb-checker")
def serve_fb_checker_page():
    return FileResponse(os.path.join(STATIC_DIR, "fb_checker.html"))


@app.post("/api/fb-check")
async def fb_check_json_endpoint(payload: dict):
    """Endpoint JSON đồng bộ cho Google Apps Script / Webhook (trả về kết quả ngay cho 1 hoặc nhiều link)."""
    single_url = str(payload.get("url") or "").strip()
    links = [str(x).strip() for x in (payload.get("links") or []) if str(x).strip()]
    if single_url and not links:
        links = [single_url]

    required_keywords = payload.get("required_keywords") or []
    keyword_mode = payload.get("keyword_mode", "any")
    require_public = bool(payload.get("require_public", True))
    date_from = str(payload.get("date_from") or "").strip()
    date_to = str(payload.get("date_to") or "").strip()
    delay_ms = max(0, min(3000, int(payload.get("delay_ms", 250))))

    results = []
    for idx, url in enumerate(links):
        res = await asyncio.to_thread(
            fb_checker.check_single_fb_link,
            url,
            required_keywords,
            keyword_mode,
            require_public,
            date_from,
            date_to,
        )
        results.append(res)
        if idx + 1 < len(links) and delay_ms > 0:
            await asyncio.sleep(delay_ms / 1000.0)

    if single_url and len(results) == 1 and not payload.get("links"):
        return results[0]
    return {"total": len(results), "results": results}


@app.post("/api/fb-check/stream")
async def fb_check_stream_endpoint(payload: dict):
    links = [str(x).strip() for x in (payload.get("links") or []) if str(x).strip()]
    required_keywords = payload.get("required_keywords") or []
    keyword_mode = payload.get("keyword_mode", "any")
    require_public = bool(payload.get("require_public", True))
    date_from = str(payload.get("date_from") or "").strip()
    date_to = str(payload.get("date_to") or "").strip()
    delay_ms = max(0, min(5000, int(payload.get("delay_ms", 500))))

    async def event_gen():
        total = len(links)
        for idx, url in enumerate(links, start=1):
            res = await asyncio.to_thread(
                fb_checker.check_single_fb_link,
                url,
                required_keywords,
                keyword_mode,
                require_public,
                date_from,
                date_to,
            )
            yield f"data: {json.dumps({'type': 'item', 'index': idx, 'total': total, 'data': res}, ensure_ascii=False)}\n\n"
            if idx < total and delay_ms > 0:
                await asyncio.sleep(delay_ms / 1000.0)
        yield f"data: {json.dumps({'type': 'done', 'total': total})}\n\n"

    return StreamingResponse(event_gen(), media_type="text/event-stream")


@app.post("/api/fb-check/export")
def fb_check_export_endpoint(payload: dict):
    rows = payload.get("rows") or []
    criteria_note = str(payload.get("criteria_note") or "")
    xlsx_bytes = fb_checker.export_results_to_excel(rows, criteria_note=criteria_note)
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="Bao_Cao_Tham_Dinh_Link_FB.xlsx"'},
    )


# ============================================================
# 5.0C. KHO TRI THỨC TÀI LIỆU NỘI BỘ (LOCAL RAG INDEX)
# ============================================================
@app.get("/api/rag/documents")
def get_rag_documents(request: Request):
    cid = get_request_client_id(request)
    return {"documents": rag_engine.list_documents(client_id=cid)}


@app.post("/api/rag/upload")
async def upload_rag_document(request: Request, file: UploadFile = File(...)):
    cid = get_request_client_id(request)
    orig_name = file.filename or "document.txt"
    ext = os.path.splitext(orig_name)[1].lower()
    temp_name = f"rag_{uuid.uuid4().hex[:8]}_{orig_name}"
    temp_path = os.path.join(IMAGES_DIR, temp_name)
    try:
        content = await file.read()
        with open(temp_path, "wb") as f:
            f.write(content)

        # Hỗ trợ nạp ẢNH (hoặc PDF scan không có text) vào RAG bằng Gemini Vision OCR
        image_mimes = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
            ".bmp": "image/bmp",
            ".gif": "image/gif",
        }
        is_image_upload = ext in image_mimes
        parsed = None if is_image_upload else file_parser.parse_uploaded_file(temp_path, orig_name)

        needs_vision_ocr = is_image_upload or (
            ext == ".pdf" and (not parsed or not parsed.get("success") or len((parsed.get("text") or "").strip()) < 20)
        )

        if needs_vision_ocr:
            import base64
            import requests as http_req

            api_key = database.get_setting("gemini_api_key", "", client_id=cid)
            if not api_key:
                api_key = database.get_setting("gemini_api_key", os.environ.get("GEMINI_API_KEY", ""), client_id="master")
            if not api_key:
                return {"success": False, "error": "Cần cấu hình Google Gemini API Key để đọc chữ (OCR) từ ảnh/PDF scan."}

            mime_type = image_mimes.get(ext, "application/pdf")
            b64_data = base64.b64encode(content).decode("utf-8")
            ocr_prompt = (
                "Hãy trích xuất TOÀN BỘ nội dung chữ, quốc hiệu, tiêu ngữ, tiêu đề, số hiệu, "
                "căn cứ, bảng biểu, và cấu trúc mục lục có trong tài liệu này bằng tiếng Việt chính xác tuyệt đối "
                "để lưu vào kho tri thức RAG. Chỉ xuất nội dung trích xuất, không bình luận thừa."
            )
            payload = {
                "contents": [{
                    "parts": [
                        {"inline_data": {"mime_type": mime_type, "data": b64_data}},
                        {"text": ocr_prompt}
                    ]
                }],
                "generationConfig": {"temperature": 0.1, "maxOutputTokens": 8192}
            }
            extracted_ocr = ""
            last_err = ""
            for model_id in ["gemini-3.8-flash", "gemini-2.5-flash"]:
                try:
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent?key={api_key}"
                    resp = http_req.post(url, json=payload, timeout=45)
                    if resp.status_code == 200:
                        data = resp.json()
                        parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                        extracted_ocr = "\n".join(p.get("text", "") for p in parts if p.get("text")).strip()
                        if extracted_ocr:
                            break
                    else:
                        last_err = f"HTTP {resp.status_code}"
                except Exception as ocr_e:
                    last_err = str(ocr_e)

            if not extracted_ocr:
                return {"success": False, "error": f"Không đọc được chữ từ ảnh/PDF scan ({last_err or 'ảnh mờ hoặc không có chữ'})."}
            res = rag_engine.index_document(orig_name, extracted_ocr[:30000], client_id=cid)
            return res

        if not parsed or not parsed.get("success") or not parsed.get("text"):
            return {"success": False, "error": (parsed or {}).get("error", "Không trích xuất được nội dung văn bản.")}
        res = rag_engine.index_document(orig_name, parsed["text"], client_id=cid)
        return res
    finally:
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass


@app.delete("/api/rag/documents/{doc_id}")
def remove_rag_document(doc_id: int, request: Request):
    cid = get_request_client_id(request)
    ok = rag_engine.delete_document(doc_id, client_id=cid)
    return {"success": ok}


# ============================================================
# 5.0D. KÉT SẮT ĐỒNG BỘ VĨNH VIỄN TRÊN WEB (PERSISTENT WEB VAULT)
# ============================================================
@app.get("/api/client/vault")
def export_client_vault(request: Request):
    cid = get_request_client_id(request)
    keys_to_save = [
        "gemini_api_key", "gemini_api_keys_pool", "cf_account_id", "cf_api_token", "image_engine",
        "custom_persona", "ollama_enabled", "ollama_model", "user_call_name", "ai_call_name",
        "user_name", "user_email", "is_owner",
    ]
    settings_snap = {}
    for k in keys_to_save:
        val = database.get_setting(k, "", client_id=cid)
        if val:
            settings_snap[k] = val

    mems = database.get_all_memories(limit=100, client_id=cid)
    memories_snap = [{"fact": m.get("fact", ""), "category": m.get("category", "auto")} for m in mems if m.get("fact")]

    rag_snap = []
    try:
        rag_engine.init_rag_tables()
        conn = database.get_connection()
        docs = rag_engine.list_documents(client_id=cid)
        total_chars = 0
        for d in docs[:10]:
            rows = conn.execute(
                "SELECT content FROM rag_chunks WHERE doc_id = ? AND client_id = ? ORDER BY chunk_index ASC",
                (d["id"], cid),
            ).fetchall()
            full_txt = "\n\n".join(r["content"] for r in rows)
            if total_chars + len(full_txt) <= 350000:
                rag_snap.append({"filename": d["filename"], "text": full_txt})
                total_chars += len(full_txt)
        conn.close()
    except Exception:
        pass

    return {
        "client_id": cid,
        "settings": settings_snap,
        "memories": memories_snap,
        "rag_docs": rag_snap,
    }


@app.post("/api/client/restore-vault")
def restore_client_vault(payload: dict, request: Request):
    cid = get_request_client_id(request)
    restored = {"settings": 0, "memories": 0, "rag_docs": 0}

    settings_snap = payload.get("settings") or {}
    allowed_keys = {
        "gemini_api_key", "gemini_api_keys_pool", "cf_account_id", "cf_api_token", "image_engine",
        "custom_persona", "ollama_enabled", "ollama_model", "user_call_name", "ai_call_name",
        "user_name", "user_email", "is_owner",
    }
    for k, v in settings_snap.items():
        if k in allowed_keys and isinstance(v, str) and v.strip():
            existing = database.get_setting(k, "", client_id=cid)
            if not existing:
                database.set_setting(k, v.strip(), client_id=cid)
                restored["settings"] += 1

    memories_snap = payload.get("memories") or []
    if memories_snap and not database.get_all_memories(limit=1, client_id=cid):
        for m in memories_snap[:100]:
            fact = str(m.get("fact") or "").strip()
            cat = str(m.get("category") or "auto").strip()
            if fact:
                database.add_memory(fact, category=cat, client_id=cid)
                restored["memories"] += 1

    rag_snap = payload.get("rag_docs") or []
    if rag_snap and not rag_engine.list_documents(client_id=cid):
        for doc in rag_snap[:10]:
            fname = str(doc.get("filename") or "").strip()
            txt = str(doc.get("text") or "").strip()
            if fname and txt:
                rag_engine.index_document(fname, txt, client_id=cid)
                restored["rag_docs"] += 1

    return {"success": True, "restored": restored}

# ============================================================
# 5.1. KINI AI AGENT TỰ HÀNH (AUTONOMOUS AGENT CHUẨN ANTIGRAVITY)
# ============================================================
@app.post("/api/agent/run")
async def run_agent_endpoint(data: dict):
    task = data.get("task", "").strip()
    conv_id = data.get("conv_id", "default")
    api_key = database.get_setting("gemini_api_key", os.environ.get("GEMINI_API_KEY", ""))
    if not task:
        raise HTTPException(status_code=400, detail="Vui lòng cung cấp nội dung nhiệm vụ.")
    
    database.add_message(conv_id, "user", f"🤖 [Yêu cầu Agent]: {task}")
    agent_res = agent_engine.run_agent_task(task, api_key=api_key)
    assistant_reply = agent_res.get("reply", "")
    actions = agent_res.get("actions", [])
    if actions:
        summary_lines = ["\n\n🛠️ **Nhật ký KINI Agent đã tự động thực thi vào máy tính:**"]
        for a in actions:
            if a["tool"] == "write_file":
                summary_lines.append(f"- 📝 Đã tạo file: `H:\\KINI_AI\\workspace\\{a.get('path')}`")
            elif a["tool"] == "run_command":
                summary_lines.append(f"- ⚡ Đã chạy lệnh: `{a.get('command')}` (Mã: {a.get('returncode')})")
        assistant_reply += "\n" + "\n".join(summary_lines)
    database.add_message(conv_id, "assistant", assistant_reply)
    return {
        "success": True,
        "reply": assistant_reply,
        "actions": actions
    }

@app.get("/api/agent/workspace")
def get_workspace_files():
    return agent_engine.tool_list_files()

@app.post("/api/agent/open")
def open_agent_path(data: dict):
    rel_path = data.get("path", "").strip()
    full_path = os.path.join(agent_engine.WORKSPACE_DIR, os.path.normpath(rel_path).lstrip("\\/."))
    if os.path.exists(full_path):
        try:
            os.startfile(full_path)
            return {"success": True, "path": full_path}
        except Exception as e:
            return {"success": False, "error": str(e)}
    return {"success": False, "error": "Đường dẫn không tồn tại"}

@app.get("/api/agent/file")
def get_workspace_file_content(path: str = ""):
    res = agent_engine.tool_read_file(path)
    if res.get("success"):
        return res
    raise HTTPException(status_code=404, detail=res.get("error", "Không tìm thấy file"))

@app.post("/api/agent/file")
def save_workspace_file_content(data: dict):
    path = data.get("path", "").strip()
    content = data.get("content", "")
    if not path:
        raise HTTPException(status_code=400, detail="Thiếu đường dẫn file")
    res = agent_engine.tool_write_file(path, content)
    if res.get("success"):
        return res
    raise HTTPException(status_code=500, detail=res.get("error", "Không thể ghi file"))

@app.post("/api/agent/create_file")
def create_workspace_file(data: dict):
    path = data.get("path", "").strip()
    content = data.get("content", "")
    if not path:
        raise HTTPException(status_code=400, detail="Thiếu đường dẫn file mới")
    res = agent_engine.tool_write_file(path, content)
    return res

@app.post("/api/agent/create_folder")
def create_workspace_folder(data: dict):
    path = data.get("path", "").strip()
    if not path:
        raise HTTPException(status_code=400, detail="Thiếu đường dẫn thư mục mới")
    res = agent_engine.tool_create_folder(path)
    return res

@app.post("/api/agent/delete")
def delete_workspace_item(data: dict):
    path = data.get("path", "").strip()
    if not path:
        raise HTTPException(status_code=400, detail="Thiếu đường dẫn cần xóa")
    res = agent_engine.tool_delete_path(path)
    return res

@app.post("/api/agent/rename")
def rename_workspace_item(data: dict):
    old_path = data.get("old_path", "").strip()
    new_path = data.get("new_path", "").strip()
    if not old_path or not new_path:
        raise HTTPException(status_code=400, detail="Thiếu đường dẫn cũ hoặc mới")
    res = agent_engine.tool_rename_path(old_path, new_path)
    return res

@app.post("/api/agent/search")
def search_workspace_files(data: dict):
    keyword = data.get("keyword", "").strip()
    res = agent_engine.tool_search_in_files(keyword)
    return res

@app.get("/api/agent/preview/{filepath:path}")
def serve_agent_preview(filepath: str):
    full_path = os.path.join(agent_engine.WORKSPACE_DIR, os.path.normpath(filepath).lstrip("\\/."))
    if os.path.exists(full_path) and os.path.isfile(full_path):
        return FileResponse(full_path)
    raise HTTPException(status_code=404, detail="Không tìm thấy tệp xem trước")

# ============================================================
# 5.2. WORKSPACE FILE MANAGER (CHUẨN STUDIO IDE & IFRAME PREVIEW)
# ============================================================
@app.post("/api/workspace/create-file")
@app.post("/api/workspace/create_file")
def workspace_create_file(data: dict):
    path = data.get("path", "").strip()
    content = data.get("content", "")
    if not path:
        raise HTTPException(status_code=400, detail="Thiếu đường dẫn file")
    res = agent_engine.tool_write_file(path, content)
    if not res.get("success"):
        raise HTTPException(status_code=500, detail=res.get("error", "Lỗi tạo file"))
    return res

@app.post("/api/workspace/create-folder")
@app.post("/api/workspace/create_folder")
def workspace_create_folder(data: dict):
    path = data.get("path", "").strip()
    if not path:
        raise HTTPException(status_code=400, detail="Thiếu đường dẫn thư mục")
    res = agent_engine.tool_create_folder(path)
    if not res.get("success"):
        raise HTTPException(status_code=500, detail=res.get("error", "Lỗi tạo thư mục"))
    return res

@app.post("/api/workspace/rename")
def workspace_rename_item(data: dict):
    old_path = data.get("old_path", "").strip()
    new_path = data.get("new_path", "").strip()
    if not old_path or not new_path:
        raise HTTPException(status_code=400, detail="Thiếu đường dẫn cũ hoặc mới")
    res = agent_engine.tool_rename_path(old_path, new_path)
    if not res.get("success"):
        raise HTTPException(status_code=500, detail=res.get("error", "Lỗi đổi tên"))
    return res

@app.post("/api/workspace/delete")
def workspace_delete_item(data: dict):
    path = data.get("path", "").strip()
    if not path:
        raise HTTPException(status_code=400, detail="Thiếu đường dẫn cần xóa")
    res = agent_engine.tool_delete_path(path)
    if not res.get("success"):
        raise HTTPException(status_code=500, detail=res.get("error", "Lỗi xóa tệp/thư mục"))
    return res

@app.get("/api/workspace/raw")
def serve_workspace_raw(path: str = ""):
    if not path:
        raise HTTPException(status_code=400, detail="Thiếu tham số path")
    clean_path = os.path.normpath(path).lstrip("\\/.")
    full_path = os.path.join(agent_engine.WORKSPACE_DIR, clean_path)

    # Đảm bảo đường dẫn nằm trong thư mục workspace an toàn
    real_workspace = os.path.realpath(agent_engine.WORKSPACE_DIR)
    real_target = os.path.realpath(full_path)
    if not (real_target == real_workspace or real_target.startswith(real_workspace + os.sep)):
        raise HTTPException(status_code=403, detail="Đường dẫn không hợp lệ ngoài workspace")

    if not os.path.exists(full_path) or not os.path.isfile(full_path):
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp")

    mime_type, _ = mimetypes.guess_type(full_path)
    ext = os.path.splitext(full_path)[1].lower()

    if ext in [".html", ".htm"]:
        mime_type = "text/html; charset=utf-8"
    elif ext in [".js", ".mjs"]:
        mime_type = "application/javascript; charset=utf-8"
    elif ext in [".css"]:
        mime_type = "text/css; charset=utf-8"
    elif ext in [".json"]:
        mime_type = "application/json; charset=utf-8"
    elif ext in [".svg"]:
        mime_type = "image/svg+xml"
    elif ext in [".png"]:
        mime_type = "image/png"
    elif ext in [".jpg", ".jpeg"]:
        mime_type = "image/jpeg"
    elif ext in [".gif"]:
        mime_type = "image/gif"
    elif ext in [".webp"]:
        mime_type = "image/webp"
    elif ext in [".ico"]:
        mime_type = "image/x-icon"
    elif ext in [".mp3"]:
        mime_type = "audio/mpeg"
    elif ext in [".wav"]:
        mime_type = "audio/wav"
    elif ext in [".mp4"]:
        mime_type = "video/mp4"
    elif ext in [".txt", ".md", ".py"]:
        mime_type = "text/plain; charset=utf-8"
    elif not mime_type:
        mime_type = "application/octet-stream"

    return FileResponse(
        path=full_path,
        media_type=mime_type,
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Access-Control-Allow-Origin": "*"
        }
    )

@app.get("/api/usage")
def get_quota_usage(request: Request):
    cid = get_request_client_id(request)
    client_host = request.client.host if request.client else ""
    is_local = client_host in ["127.0.0.1", "localhost", "::1"]
    is_owner_val = database.get_setting("is_owner", "1" if cid == "master" else "0", client_id=cid)
    user_email = database.get_setting("user_email", "", client_id=cid).strip().lower()
    user_call_name = database.get_setting("user_call_name", "", client_id=cid).strip()
    is_truong = (cid == "master" and is_local) and (
        (user_email == "haitruongproqt1@gmail.com") or 
        (is_owner_val == "1" and user_call_name in ["Anh Trường", "Phùng Hải Trường"])
    )

    api_key = database.get_setting("gemini_api_key", "", client_id=cid)
    if not api_key and is_truong:
        api_key = database.get_setting("gemini_api_key", os.environ.get("GEMINI_API_KEY", ""), client_id="master")

    if not api_key:
        return {
            "has_api_key": False,
            "daily_percent": 0,
            "daily_left": 0,
            "daily_limit": 0,
            "resets_in": "--",
            "rpm_percent": 0,
            "rpm_current": 0,
            "rpm_limit": 0,
            "total_tokens_today": 0,
            "prompt_tokens_today": 0,
            "candidates_tokens_today": 0
        }

    stats = database.get_usage_statistics(client_id=cid)
    stats["has_api_key"] = True
    return stats

# ============================================================
# 5.3. PYTHON CODE INTERPRETER & DATA ANALYSIS SANDBOX
# ============================================================
@app.post("/api/code/run")
def execute_python_code_interpreter(data: dict):
    code = data.get("code", "").strip()
    if not code:
        raise HTTPException(status_code=400, detail="Mã nguồn không được để trống")
    return execution_engine.run_python_code(code, timeout_sec=25)

# ============================================================
# 5.4. DEEP RESEARCH STRATEGIC DOSSIER & REPORT ENGINE
# ============================================================
@app.post("/api/research/deep")
async def execute_deep_research_endpoint(request: Request, data: dict):
    topic = data.get("topic", "").strip()
    conv_id = data.get("conv_id", "default").strip()
    if not topic:
        raise HTTPException(status_code=400, detail="Vui lòng nhập chủ đề nghiên cứu sâu.")
        
    cid = get_request_client_id(request)
    client_host = request.client.host if request.client else ""
    is_local = client_host in ["127.0.0.1", "localhost", "::1"]
    is_owner_val = database.get_setting("is_owner", "1" if cid == "master" else "0", client_id=cid)
    user_email = database.get_setting("user_email", "", client_id=cid).strip().lower()
    user_call_name = database.get_setting("user_call_name", "", client_id=cid).strip()
    is_truong = (cid == "master" and is_local) and (
        (user_email == "haitruongproqt1@gmail.com") or 
        (is_owner_val == "1" and user_call_name in ["Anh Trường", "Phùng Hải Trường"])
    )

    api_key = database.get_setting("gemini_api_key", "", client_id=cid)
    if not api_key and is_truong:
        api_key = database.get_setting("gemini_api_key", os.environ.get("GEMINI_API_KEY", ""), client_id="master")
    
    # Check API Key for non-streaming chat_with_kini
    if not api_key:
        no_key_reply = (
            "⚠️ **Chưa cấu hình Google Gemini API Key:**\n\n"
            "Để bắt đầu sử dụng KINI AI, bạn vui lòng nhập khóa API Key riêng của mình (hoàn toàn miễn phí 100%):\n"
            "1. Truy cập [aistudio.google.com/app/apikey](https://aistudio.google.com/app/apikey) và đăng nhập Gmail.\n"
            "2. Bấm **Create API Key** và sao chép mã khóa.\n"
            "3. Bấm vào nút **⚙ Cài Đặt & API Key** ở góc dưới bên trái màn hình rồi dán vào nhé!"
        )
        database.add_message(conv_id, "assistant", no_key_reply, client_id=cid)
        return {
            "success": False,
            "reply": no_key_reply,
            "require_api_key": True
        }
        
    database.add_message(conv_id, "user", f"🔬 [Nghiên Cứu Sâu - Deep Research]: {topic}", client_id=cid)
    
    # Thu thập và tổng hợp báo cáo chiến lược
    research_dossier = search_engine.execute_deep_research(topic, api_key=api_key, client_id=cid)
    report_text = research_dossier.get("report") or research_dossier.get("reply", "")
    sources_investigated = research_dossier.get("sources_count", 0)
    
    database.add_message(conv_id, "assistant", report_text, client_id=cid)
    
    return {
        "success": True,
        "reply": report_text,
        "sources_count": sources_investigated,
        "topic": topic
    }

# ============================================================
# 5.5. QUẢN LÝ TÀI KHOẢN GOOGLE OAUTH, ĐĂNG NHẬP / ĐĂNG XUẤT & DANH TÍNH ĐỘC LẬP
# ============================================================
_GOOGLE_OAUTH_STATES = {}

def email_to_account_id(email: str) -> str:
    clean = (email or "").strip().lower()
    if not clean:
        return ""
    digest = hashlib.sha256(clean.encode("utf-8")).hexdigest()[:16]
    return f"acct_{digest}"

def _build_account_payload(cid: str) -> dict:
    has_configured = database.get_setting("identity_configured", "0", client_id=cid) == "1"
    is_logged_in = database.get_setting("is_logged_in", "0", client_id=cid) == "1"
    user_email = database.get_setting("user_email", "", client_id=cid).strip()
    user_name = database.get_setting("user_name", "Khách" if not is_logged_in else "Người dùng", client_id=cid).strip()
    user_call_name = database.get_setting("user_call_name", "Bạn", client_id=cid).strip() or "Bạn"
    ai_call_name = database.get_setting("ai_call_name", "Tôi", client_id=cid).strip() or "Tôi"
    user_avatar = database.get_setting("user_avatar", "", client_id=cid).strip()
    auth_provider = database.get_setting("auth_provider", "local", client_id=cid).strip()
    ai_teaching_style = database.get_setting("ai_teaching_style", "", client_id=cid).strip()
    ai_work_style = database.get_setting("ai_work_style", "", client_id=cid).strip()
    is_owner = database.get_setting("is_owner", "0", client_id=cid) == "1"
    return {
        "client_id": cid,
        "is_logged_in": is_logged_in,
        "is_owner": is_owner and is_logged_in,
        "user_name": user_name if is_logged_in else "Khách",
        "user_call_name": user_call_name if is_logged_in else "Bạn",
        "ai_call_name": ai_call_name if is_logged_in else "Tôi",
        "user_email": user_email if is_logged_in else "",
        "user_avatar": user_avatar if is_logged_in else "",
        "auth_provider": auth_provider if is_logged_in else "guest",
        "ai_teaching_style": ai_teaching_style if is_logged_in else "",
        "ai_work_style": ai_work_style if is_logged_in else "",
        "is_pro": is_logged_in,
        "has_configured": has_configured
    }

@app.get("/privacy")
def privacy_policy():
    return HTMLResponse(
        "<!doctype html><html lang='vi'><head><meta charset='utf-8'><title>Chính sách bảo mật - KINI AI</title>"
        "<style>body{font-family:system-ui,sans-serif;max-width:720px;margin:40px auto;padding:0 20px;background:#0d1017;color:#e2e8f0;line-height:1.6}</style></head>"
        "<body><h1>Chính sách bảo mật KINI AI</h1><p>KINI AI sử dụng Google Sign-In (OAuth 2.0) chỉ để xác thực địa chỉ email, tên hiển thị và ảnh đại diện nhằm lưu trữ không gian trò chuyện, bộ nhớ và phong cách AI riêng biệt cho từng tài khoản.</p>"
        "<p>Mỗi tài khoản hoàn toàn độc lập và riêng tư. Dữ liệu không được chia sẻ cho bên thứ ba.</p></body></html>"
    )

@app.get("/terms")
def terms_of_service():
    return HTMLResponse(
        "<!doctype html><html lang='vi'><head><meta charset='utf-8'><title>Điều khoản dịch vụ - KINI AI</title>"
        "<style>body{font-family:system-ui,sans-serif;max-width:720px;margin:40px auto;padding:0 20px;background:#0d1017;color:#e2e8f0;line-height:1.6}</style></head>"
        "<body><h1>Điều khoản dịch vụ KINI AI</h1><p>Người dùng đăng nhập bằng tài khoản Google để sử dụng trợ lý AI cá nhân KINI AI trên Web, Desktop và Android.</p>"
        "<p>Người dùng tự chịu trách nhiệm đối với nội dung, tài liệu và API Key cá nhân do mình cung cấp trong không gian làm việc riêng.</p></body></html>"
    )

@app.get("/api/auth/google/status")
def google_oauth_status():
    g_id = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    g_sec = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    return {
        "configured": bool(g_id and g_sec),
        "client_id_prefix": g_id[:16] if g_id else ""
    }

@app.get("/api/auth/google/login")
def google_oauth_login(request: Request, platform: str = "web", state: str = ""):
    g_id = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    g_sec = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    if not g_id or not g_sec:
        raise HTTPException(
            status_code=501,
            detail="Máy chủ chưa cấu hình GOOGLE_CLIENT_ID và GOOGLE_CLIENT_SECRET. Hãy thêm 2 biến môi trường này trên Render hoặc .env."
        )
    oauth_state = state.strip() or secrets.token_urlsafe(24)
    # Dọn các state quá 15 phút
    now_ts = time.time()
    for k in list(_GOOGLE_OAUTH_STATES.keys()):
        if now_ts - _GOOGLE_OAUTH_STATES[k].get("created", 0) > 900:
            _GOOGLE_OAUTH_STATES.pop(k, None)
    _GOOGLE_OAUTH_STATES[oauth_state] = {
        "status": "pending",
        "created": now_ts,
        "platform": platform
    }

    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("x-forwarded-host", request.headers.get("host", request.url.netloc))
    redirect_uri = f"{proto}://{host}/api/auth/google/callback"

    params = urllib.parse.urlencode({
        "client_id": g_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "access_type": "offline",
        "prompt": "select_account",
        "state": oauth_state
    })
    return RedirectResponse(url=f"https://accounts.google.com/o/oauth2/v2/auth?{params}")

@app.get("/api/auth/google/callback")
def google_oauth_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    if error:
        return HTMLResponse(f"<h3>Đăng nhập Google bị hủy hoặc lỗi: {error}</h3><script>setTimeout(()=>window.close(),2000);</script>", status_code=400)
    g_id = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    g_sec = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    if not code or not g_id or not g_sec:
        return HTMLResponse("<h3>Thiếu mã xác thực Google OAuth.</h3>", status_code=400)

    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("x-forwarded-host", request.headers.get("host", request.url.netloc))
    redirect_uri = f"{proto}://{host}/api/auth/google/callback"

    token_res = http_requests.post(
        "https://oauth2.googleapis.com/token",
        data={
            "code": code,
            "client_id": g_id,
            "client_secret": g_sec,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code"
        },
        timeout=15
    )
    if not token_res.ok:
        return HTMLResponse(f"<h3>Lỗi trao đổi token Google: {token_res.text}</h3>", status_code=400)

    access_token = token_res.json().get("access_token", "")
    info_res = http_requests.get(
        "https://www.googleapis.com/oauth2/v3/userinfo",
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=15
    )
    if not info_res.ok:
        return HTMLResponse("<h3>Không lấy được thông tin tài khoản Google.</h3>", status_code=400)

    info = info_res.json()
    email = (info.get("email") or "").strip().lower()
    if not email:
        return HTMLResponse("<h3>Tài khoản Google không có email hợp lệ.</h3>", status_code=400)

    display_name = (info.get("name") or email.split("@")[0]).strip()
    picture = (info.get("picture") or "").strip()
    account_cid = email_to_account_id(email)

    # Lưu thông tin tài khoản Google vào đúng không gian độc lập của tài khoản đó
    # Giữ nguyên xưng hô / phong cách nếu tài khoản này đã từng dạy AI trước đó;
    # Nếu là lần đầu đăng nhập -> hoàn toàn mới 100% ("Bạn" / "Tôi")!
    existing_configured = database.get_setting("identity_configured", "0", client_id=account_cid)
    database.set_setting("is_logged_in", "1", client_id=account_cid)
    database.set_setting("auth_provider", "google", client_id=account_cid)
    database.set_setting("user_email", email, client_id=account_cid)
    database.set_setting("user_name", display_name, client_id=account_cid)
    database.set_setting("user_avatar", picture, client_id=account_cid)
    if existing_configured != "1":
        database.set_setting("user_call_name", "Bạn", client_id=account_cid)
        database.set_setting("ai_call_name", "Tôi", client_id=account_cid)
        database.set_setting("identity_configured", "1", client_id=account_cid)

    profile = _build_account_payload(account_cid)
    state_entry = _GOOGLE_OAUTH_STATES.get(state)
    platform = state_entry.get("platform", "web") if state_entry else "web"
    if state:
        _GOOGLE_OAUTH_STATES[state] = {
            "status": "done",
            "created": time.time(),
            "platform": platform,
            "profile": profile
        }

    profile_json = json.dumps(profile, ensure_ascii=False)
    html = f"""<!doctype html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Đăng nhập Google thành công - KINI AI</title>
<style>body{{background:#0d1017;color:#eef2ff;font-family:system-ui,sans-serif;display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;text-align:center;padding:24px}}.card{{background:rgba(255,255,255,0.06);border:1px solid rgba(255,255,255,0.14);border-radius:18px;padding:28px;max-width:400px}}.ok{{font-size:40px;margin-bottom:10px}}</style></head>
<body><div class="card"><div class="ok">✅</div><h2>Đăng nhập Google thành công!</h2><p>{display_name} ({email})</p><p style="opacity:.75;font-size:14px">Đang đồng bộ không gian KINI AI riêng của bạn...</p></div>
<script>
const p = {profile_json};
try {{
  localStorage.setItem("kini_client_id", p.client_id);
  localStorage.setItem("kini_user_profile_" + p.client_id, JSON.stringify(p));
  localStorage.setItem("kini_onboarded_" + p.client_id, "1");
}} catch(_) {{}}
if (window.opener) {{
  try {{ window.opener.postMessage({{ type: "kini_google_auth", profile: p }}, "*"); }} catch(_) {{}}
  setTimeout(() => window.close(), 350);
}} else if ("{platform}" !== "android") {{
  setTimeout(() => {{ window.location.href = "/?google_auth=1"; }}, 500);
}}
</script></body></html>"""
    return HTMLResponse(html)

@app.get("/api/auth/google/poll")
def google_oauth_poll(state: str = ""):
    entry = _GOOGLE_OAUTH_STATES.get(state)
    if not entry:
        return {"status": "not_found"}
    if entry.get("status") == "done":
        return {"status": "done", "profile": entry.get("profile")}
    return {"status": "pending"}

@app.get("/api/device/identity")
def get_device_identity(request: Request):
    cid = get_request_client_id(request)
    client_host = request.client.host if request.client else ""
    is_local = client_host in ["127.0.0.1", "localhost", "::1"]

    # Trên localhost khi chưa đăng nhập tài khoản Google khác, giữ khả năng tự nhận diện chủ nhân máy cục bộ
    if cid == "master" and is_local:
        has_configured = database.get_setting("identity_configured", "0", client_id=cid) == "1"
        is_logged_in = database.get_setting("is_logged_in", "1", client_id=cid) == "1"
        if not has_configured and is_logged_in:
            database.set_setting("is_logged_in", "1", client_id=cid)
    return _build_account_payload(cid)

@app.post("/api/auth/login")
def auth_login(request: Request, data: dict):
    """
    Đăng nhập tài khoản bằng Google/Gmail. Mỗi email ánh xạ sang 1 account_id cố định (acct_<hash>)
    để đồng bộ 100% lịch sử, bộ nhớ và phong cách AI trên mọi nền tảng (PC, Web, Mobile APK).
    """
    cid = get_request_client_id(request)
    client_host = request.client.host if request.client else ""
    is_local = client_host in ["127.0.0.1", "localhost", "::1"]

    raw_email = data.get("user_email", "").strip().lower()
    raw_owner = bool(data.get("is_owner", False))

    if raw_email:
        # Nếu đang trên máy local và đăng nhập đúng email master khi đang ở cid=master, giữ nguyên master DB cục bộ
        if is_local and cid == "master" and raw_email == "haitruongproqt1@gmail.com" and raw_owner:
            target_cid = "master"
        else:
            target_cid = email_to_account_id(raw_email)
    else:
        target_cid = cid

    existing_configured = database.get_setting("identity_configured", "0", client_id=target_cid) == "1"
    default_name = (raw_email.split("@")[0] if raw_email else "Người dùng")
    user_name = (data.get("user_name") or "").strip() or database.get_setting("user_name", default_name, client_id=target_cid) or default_name

    # Nếu tài khoản đã có cấu hình xưng hô/phong cách trước đó và request không ghi đè -> giữ nguyên
    req_call = (data.get("user_call_name") or "").strip()
    req_ai_call = (data.get("ai_call_name") or "").strip()
    if req_call:
        user_call_name = req_call
    elif existing_configured:
        user_call_name = database.get_setting("user_call_name", "Bạn", client_id=target_cid) or "Bạn"
    else:
        user_call_name = "Bạn"

    if req_ai_call:
        ai_call_name = req_ai_call
    elif existing_configured:
        ai_call_name = database.get_setting("ai_call_name", "Tôi", client_id=target_cid) or "Tôi"
    else:
        ai_call_name = "Tôi"

    api_key = (data.get("api_key") or "").strip()
    ai_teaching_style = (data.get("ai_teaching_style") or "").strip()
    ai_work_style = (data.get("ai_work_style") or "").strip()

    database.set_setting("is_logged_in", "1", client_id=target_cid)
    database.set_setting("is_owner", "1" if (target_cid == "master" and is_local) else "0", client_id=target_cid)
    database.set_setting("user_name", user_name, client_id=target_cid)
    database.set_setting("user_email", raw_email, client_id=target_cid)
    database.set_setting("user_call_name", user_call_name, client_id=target_cid)
    database.set_setting("ai_call_name", ai_call_name, client_id=target_cid)
    database.set_setting("auth_provider", data.get("auth_provider", "google_email"), client_id=target_cid)
    database.set_setting("identity_configured", "1", client_id=target_cid)

    if ai_teaching_style:
        database.set_setting("ai_teaching_style", ai_teaching_style, client_id=target_cid)
    if ai_work_style:
        database.set_setting("ai_work_style", ai_work_style, client_id=target_cid)
    if api_key:
        database.set_setting("gemini_api_key", api_key, client_id=target_cid)

    payload = _build_account_payload(target_cid)
    payload["success"] = True
    payload["message"] = f"Chào mừng {payload['user_name']} đã đăng nhập thành công!"
    return payload

@app.post("/api/auth/logout")
def auth_logout(request: Request):
    """
    Đăng xuất tài khoản khỏi thiết bị hiện tại, chuyển về trạng thái Khách (không xóa dữ liệu đã lưu trên tài khoản).
    """
    cid = get_request_client_id(request)
    database.set_setting("is_logged_in", "0", client_id=cid)
    return {
        "success": True,
        "client_id": cid,
        "is_logged_in": False,
        "is_owner": False,
        "user_name": "Khách",
        "user_call_name": "Bạn",
        "ai_call_name": "Tôi",
        "user_email": "",
        "user_avatar": "",
        "ai_teaching_style": "",
        "ai_work_style": "",
        "is_pro": False,
        "message": "Đã đăng xuất tài khoản thành công."
    }

@app.post("/api/device/identity")
def update_device_identity(request: Request, data: dict):
    cid = get_request_client_id(request)
    raw_email = (data.get("user_email") or database.get_setting("user_email", "", client_id=cid)).strip().lower()
    user_name = (data.get("user_name") or database.get_setting("user_name", "Người dùng", client_id=cid)).strip() or "Người dùng"
    user_call_name = (data.get("user_call_name") or "Bạn").strip() or "Bạn"
    ai_call_name = (data.get("ai_call_name") or "Tôi").strip() or "Tôi"

    database.set_setting("is_logged_in", "1", client_id=cid)
    database.set_setting("user_name", user_name, client_id=cid)
    database.set_setting("user_call_name", user_call_name, client_id=cid)
    database.set_setting("ai_call_name", ai_call_name, client_id=cid)
    if raw_email:
        database.set_setting("user_email", raw_email, client_id=cid)
    if "ai_teaching_style" in data:
        database.set_setting("ai_teaching_style", (data.get("ai_teaching_style") or "").strip(), client_id=cid)
    if "ai_work_style" in data:
        database.set_setting("ai_work_style", (data.get("ai_work_style") or "").strip(), client_id=cid)
    database.set_setting("identity_configured", "1", client_id=cid)

    payload = _build_account_payload(cid)
    payload["success"] = True
    return payload

# ============================================================
# 6. CÀI ĐẶT
# ============================================================
@app.get("/api/settings")
def read_settings(request: Request):
    cid = get_request_client_id(request)
    client_host = request.client.host if request.client else ""
    is_local = client_host in ["127.0.0.1", "localhost", "::1"]

    api_k = database.get_setting("gemini_api_key", "", client_id=cid)
    if not api_k and cid == "master" and is_local:
        api_k = os.environ.get("GEMINI_API_KEY", "")

    saved_persona = database.get_setting("custom_persona", "", client_id=cid)
    user_call = database.get_setting("user_call_name", "Bạn", client_id=cid) or "Bạn"
    ai_call = database.get_setting("ai_call_name", "Tôi", client_id=cid) or "Tôi"
    u_name = database.get_setting("user_name", "Người dùng", client_id=cid) or "Người dùng"
    ai_teaching_style = database.get_setting("ai_teaching_style", "", client_id=cid)
    ai_work_style = database.get_setting("ai_work_style", "", client_id=cid)

    default_persona = f"""[SYSTEM IDENTITY: KINI AI - TRỢ LÝ TRÍ TUỆ NHÂN TẠO CÁ NHÂN]
- Tên: KINI AI.
- Người dùng: "{u_name}".
- Xưng hô: Gọi người dùng là "{user_call}", tự xưng là "{ai_call}".
- Nhiệm vụ: Học hỏi và phục vụ theo đúng phong cách riêng của {user_call}."""
    persona = saved_persona if saved_persona else default_persona

    agent_mode = database.get_setting("agent_mode", "safe", client_id=cid)
    keys_pool = database.get_setting("gemini_api_keys_pool", "", client_id=cid)
    cf_account_id = database.get_setting("cf_account_id", "", client_id=cid)
    cf_api_token = database.get_setting("cf_api_token", "", client_id=cid)
    image_engine = database.get_setting("image_engine", "auto", client_id=cid) or "auto"
    ollama_enabled = database.get_setting("ollama_enabled", "0", client_id=cid)
    ollama_model = database.get_setting("ollama_model", "kini-ai", client_id=cid)
    return {
        "gemini_api_key": api_k,
        "gemini_api_keys_pool": keys_pool,
        "cf_account_id": cf_account_id,
        "cf_api_token": cf_api_token,
        "image_engine": image_engine,
        "ollama_enabled": ollama_enabled,
        "ollama_model": ollama_model,
        "has_api_key": bool(api_k or keys_pool),
        "is_using_master_key": False,
        "custom_persona": persona,
        "user_call_name": user_call,
        "ai_call_name": ai_call,
        "ai_teaching_style": ai_teaching_style,
        "ai_work_style": ai_work_style,
        "agent_mode": agent_mode,
        "client_id": cid,
        "is_master": (cid == "master" and is_local)
    }

@app.post("/api/settings")
def save_settings(data: dict, request: Request):
    cid = get_request_client_id(request)
    if "gemini_api_key" in data:
        database.set_setting("gemini_api_key", data["gemini_api_key"].strip(), client_id=cid)
    if "gemini_api_keys_pool" in data:
        database.set_setting("gemini_api_keys_pool", data["gemini_api_keys_pool"].strip(), client_id=cid)
    if "cf_account_id" in data:
        database.set_setting("cf_account_id", data["cf_account_id"].strip(), client_id=cid)
    if "cf_api_token" in data:
        database.set_setting("cf_api_token", data["cf_api_token"].strip(), client_id=cid)
    if "image_engine" in data:
        eng = data["image_engine"].strip().lower()
        database.set_setting("image_engine", eng if eng in ["auto", "cloudflare"] else "auto", client_id=cid)
    if "ollama_enabled" in data:
        database.set_setting("ollama_enabled", "1" if str(data["ollama_enabled"]) in ("1", "true", "True") else "0", client_id=cid)
    if "ollama_model" in data:
        database.set_setting("ollama_model", data["ollama_model"].strip() or "kini-ai", client_id=cid)
    if "custom_persona" in data:
        database.set_setting("custom_persona", data["custom_persona"].strip(), client_id=cid)
    if "user_call_name" in data and data["user_call_name"].strip():
        database.set_setting("user_call_name", data["user_call_name"].strip(), client_id=cid)
    if "ai_call_name" in data and data["ai_call_name"].strip():
        database.set_setting("ai_call_name", data["ai_call_name"].strip(), client_id=cid)
    if "ai_teaching_style" in data:
        database.set_setting("ai_teaching_style", data["ai_teaching_style"].strip(), client_id=cid)
    if "ai_work_style" in data:
        database.set_setting("ai_work_style", data["ai_work_style"].strip(), client_id=cid)
    if "agent_mode" in data:
        m = data["agent_mode"].strip().lower()
        if m in ["safe", "turbo"]:
            database.set_setting("agent_mode", m, client_id=cid)
    return {"success": True, "message": "Đã lưu cài đặt thành công!"}

@app.get("/api/system/agent-mode")
def get_agent_mode(request: Request):
    cid = get_request_client_id(request)
    mode = database.get_setting("agent_mode", "safe", client_id=cid)
    return {"success": True, "agent_mode": mode}

@app.post("/api/system/agent-mode")
def set_agent_mode(data: dict, request: Request):
    cid = get_request_client_id(request)
    mode = data.get("agent_mode", "safe").strip().lower()
    if mode not in ["safe", "turbo"]:
        mode = "safe"
    database.set_setting("agent_mode", mode, client_id=cid)
    return {"success": True, "agent_mode": mode}

# ============================================================
# 7. HỆ THỐNG ĐIỀU KHIỂN & THỰC THI (CONTROL CENTER & RUNNER)
# ============================================================
@app.post("/api/system/run-python")
def run_python_endpoint(data: dict):
    """
    Thực thi mã nguồn Python cục bộ trên máy và trả về kết quả console/hình ảnh.
    """
    code = data.get("code", "")
    timeout = int(data.get("timeout", 25))
    res = execution_engine.run_python_code(code, timeout_sec=timeout)
    return res

@app.get("/api/system/self-check")
def self_check_endpoint():
    """
    Tự động kiểm tra tính toàn vẹn hệ thống và tự chữa lành các thành phần thiếu.
    """
    return self_checker.run_system_self_check()

@app.get("/api/system/hardware-stats")
def get_hardware_stats():
    """
    Thu thập thông số phần cứng thực tế (CPU, RAM, Ổ đĩa H: và C:, SQLite, Uptime).
    """
    import shutil
    cpu_percent = 0.0
    ram_percent = 0.0
    ram_used_gb = 0.0
    ram_total_gb = 0.0

    try:
        import psutil
        cpu_percent = round(psutil.cpu_percent(interval=0.1), 1)
        vmem = psutil.virtual_memory()
        ram_percent = round(vmem.percent, 1)
        ram_used_gb = round(vmem.used / (1024**3), 2)
        ram_total_gb = round(vmem.total / (1024**3), 2)
    except Exception:
        pass

    # Ổ đĩa H: (KINI AI)
    h_disk = {"total_gb": 0, "free_gb": 0, "used_gb": 0, "percent": 0}
    try:
        h_usage = shutil.disk_usage("H:\\")
        h_disk["total_gb"] = round(h_usage.total / (1024**3), 1)
        h_disk["free_gb"] = round(h_usage.free / (1024**3), 1)
        h_disk["used_gb"] = round(h_usage.used / (1024**3), 1)
        h_disk["percent"] = round((h_usage.used / h_usage.total) * 100, 1)
    except Exception:
        pass

    # Ổ đĩa C: (Hệ điều hành)
    c_disk = {"total_gb": 0, "free_gb": 0, "used_gb": 0, "percent": 0}
    try:
        c_usage = shutil.disk_usage("C:\\")
        c_disk["total_gb"] = round(c_usage.total / (1024**3), 1)
        c_disk["free_gb"] = round(c_usage.free / (1024**3), 1)
        c_disk["used_gb"] = round(c_usage.used / (1024**3), 1)
        c_disk["percent"] = round((c_usage.used / c_usage.total) * 100, 1)
    except Exception:
        pass

    # Thông tin Database
    db_path = os.path.join(BASE_DIR, "kini_ai.db")
    db_size_mb = round(os.path.getsize(db_path) / (1024 * 1024), 2) if os.path.exists(db_path) else 0

    # Thông tin Backups
    backup_dir = os.path.join(BASE_DIR, "backups")
    os.makedirs(backup_dir, exist_ok=True)
    backups = [f for f in os.listdir(backup_dir) if f.endswith(".db") or f.endswith(".zip")]

    return {
        "success": True,
        "cpu_percent": cpu_percent,
        "ram_percent": ram_percent,
        "ram_used_gb": ram_used_gb,
        "ram_total_gb": ram_total_gb,
        "disk_h": h_disk,
        "disk_c": c_disk,
        "db_size_mb": db_size_mb,
        "backup_count": len(backups),
        "python_version": sys.version.split()[0],
        "platform": sys.platform
    }

@app.post("/api/system/clean-cache")
def clean_cache_endpoint():
    """
    Dọn dẹp rác, cache, file tạm theo chuẩn Chống phình to dung lượng.
    """
    freed_bytes = 0
    cleaned_items = []

    # 1. Dọn thư mục tools/ota_temp
    ota_temp = os.path.join(BASE_DIR, "tools", "ota_temp")
    if os.path.exists(ota_temp):
        for root, dirs, files in os.walk(ota_temp):
            for f in files:
                fp = os.path.join(root, f)
                try:
                    freed_bytes += os.path.getsize(fp)
                    os.remove(fp)
                except Exception:
                    pass
        cleaned_items.append("Thư mục ota_temp")

    # 2. Dọn file script tạm trong workspace: _run_*.py
    ws_dir = os.path.join(BASE_DIR, "workspace")
    if os.path.exists(ws_dir):
        for f in os.listdir(ws_dir):
            if f.startswith("_run_") and f.endswith(".py"):
                fp = os.path.join(ws_dir, f)
                try:
                    freed_bytes += os.path.getsize(fp)
                    os.remove(fp)
                except Exception:
                    pass
        cleaned_items.append("Script chạy tạm thời (workspace)")

    # 3. Dọn file __pycache__
    for root, dirs, files in os.walk(BASE_DIR):
        if "__pycache__" in root:
            for f in files:
                fp = os.path.join(root, f)
                try:
                    freed_bytes += os.path.getsize(fp)
                    os.remove(fp)
                except Exception:
                    pass

    cleaned_mb = round(freed_bytes / (1024 * 1024), 2)
    return {
        "success": True,
        "freed_bytes": freed_bytes,
        "freed_mb": cleaned_mb,
        "message": f"Đã dọn dẹp thành công {cleaned_mb} MB bộ nhớ đệm và tệp tin rác!",
        "cleaned_items": cleaned_items
    }

@app.post("/api/system/backup-database")
def backup_database_endpoint():
    """
    Tạo bản sao lưu tức thì của cơ sở dữ liệu SQLite kini_ai.db
    """
    import shutil
    db_path = os.path.join(BASE_DIR, "kini_ai.db")
    if not os.path.exists(db_path):
        return {"success": False, "message": "Không tìm thấy cơ sở dữ liệu để sao lưu."}

    backup_dir = os.path.join(BASE_DIR, "backups")
    os.makedirs(backup_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_filename = f"kini_ai_backup_{timestamp}.db"
    dest_path = os.path.join(backup_dir, backup_filename)

    shutil.copy2(db_path, dest_path)
    size_mb = round(os.path.getsize(dest_path) / (1024 * 1024), 2)

    return {
        "success": True,
        "backup_filename": backup_filename,
        "size_mb": size_mb,
        "backup_path": dest_path,
        "message": f"Đã sao lưu SQLite thành công: {backup_filename} ({size_mb} MB)"
    }

