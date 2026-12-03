import os
import uuid
import time
import random
import urllib.parse
import requests
import re
import logging
from typing import Dict, Any, Optional

logger = logging.getLogger("ImageGenerator")

IMAGES_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "generated_images")
os.makedirs(IMAGES_DIR, exist_ok=True)

# Từ điển phong cách nghệ thuật
STYLE_PROMPTS = {
    "realistic": "photorealistic, hyper-realistic, 8k resolution, highly detailed, dramatic studio lighting, masterpiece",
    "3d": "3D render, Pixar style, Unreal Engine 5, smooth textures, vibrant colors, raytracing, octane render",
    "cinematic": "cinematic shot, moody lighting, depth of field, 35mm photograph, IMAX quality, atmospheric, epic composition",
    "anime": "modern anime style, Makoto Shinkai style, vibrant colors, detailed line art, beautiful lighting, aesthetic",
    "cyberpunk": "cyberpunk style, neon lights, futuristic city, glowing neon cyan and purple, high tech, highly detailed",
    "oil": "classic oil painting, visible brushstrokes, textured canvas, artistic lighting, fine art masterpiece"
}

def optimize_prompt_with_gemini(prompt: str, style: str = "realistic", api_key: str = "", client_id: str = "master") -> str:
    """
    Sử dụng Gemini AI để dịch và tối ưu hóa mô tả tiếng Việt thành Prompt tiếng Anh đỉnh cao,
    chuẩn xác đúng nội dung người dùng yêu cầu và am hiểu văn hóa Việt Nam.
    """
    try:
        from . import gemini_client
        p_low = prompt.lower()
        extra_rules = ""
        if any(k in p_low for k in ["cờ tổ quốc", "quốc kỳ", "cờ việt nam", "cờ đỏ sao vàng", "lá cờ việt"]):
            extra_rules += (
                "- VIETNAMESE NATIONAL FLAG (CRITICAL): 'cờ tổ quốc' / 'quốc kỳ' ALWAYS means the **National Flag of Vietnam**! "
                "Describe it explicitly as: 'a vibrant crimson red rectangular flag with a single large sharp five-pointed golden yellow star centered cleanly in the middle (National Flag of Vietnam), waving smoothly in crisp bright daylight against a clear blue sky, sharp focus on the flag fabric and yellow star, no lens flare, no sun glare'. "
                "STRICTLY FORBIDDEN to generate the US flag or any other country's flag.\n"
            )

        if any(k in p_low for k in ["biên phòng", "bộ đội", "tuần tra"]):
            extra_rules += (
                "- VIETNAMESE BORDER GUARD UNIFORM (CRITICAL VISUAL ACCURACY): Adult Vietnamese Border Guard soldiers wearing **deep forest-green (emerald dark green) military uniforms** (NEVER brown/tan/Soviet style): "
                "dark forest-green peaked kepi cap with a **distinct bright green horizontal band**, **golden-yellow cap cord**, black visor with gold trim, and a **circular red-and-gold star military emblem framed by golden pine/laurel branches**; "
                "deep forest-green shirt with **green shoulder epaulets edged in red piping with gold stars**, brass gold buttons, a **small blue rectangular chest nameplate** on the right chest, and a **colorful winged Border Guard emblem** on the left chest; "
                "realistic Vietnamese adult facial features, friendly determined expression. If patrolling at sea, place them on a modern coastal patrol boat on blue ocean waves.\n"
            )

        sys_prompt = (
            "You are a world-class AI Image Prompt Engineer specializing in Google Gemini Image Generation (Nano Banana / Imagen).\n"
            "Convert the user's request faithfully into ONE ultra-detailed, artistic English prompt paragraph.\n\n"
            "STRICT RULES:\n"
            "1. FAITHFULNESS: Follow ONLY what the user actually asked for! NEVER invent random children, babies, or unrelated characters unless the user explicitly asked for them.\n"
            "2. VIETNAMESE CULTURAL ACCURACY: Understand Vietnamese terms accurately (e.g., 'cờ tổ quốc' = National Flag of Vietnam: red background with one large 5-pointed yellow star in the center; 'áo dài' = traditional Vietnamese dress; 'chùa Một Cột', 'Hồ Gươm', etc.).\n"
            f"{extra_rules}"
            "3. 3D LOGO / BADGE (if requested): Design a sleek, clean, luxury 3D metallic & glass circular emblem badge with crisp lighting, Octane 3D render, Pixar-grade material quality, 8K, centered composition, NO distorted faces.\n"
            "4. REALISTIC PHOTOGRAPHY (if requested): Hyper-realistic 8K DSLR photograph, natural lighting, sharp focus, dramatic composition, no AI artifacts.\n"
            "5. Output ONLY the final English prompt. No explanations, no markdown, no quotes."
        )
        for m_mode in ["hydrogen", "flash", "flash-3.5"]:
            res = gemini_client.ask_gemini(
                messages=[{"role": "user", "content": f"Create a faithful, ultra-high quality English image prompt for: '{prompt}' (Art style: {style})"}],
                api_key=api_key,
                system_instruction=sys_prompt,
                model_mode=m_mode,
                client_id=client_id,
                thinking_level="low",
            )
            if res.get("success") and res.get("reply"):
                enhanced = res["reply"].strip().replace('"', '').replace('\n', ' ').strip()
                if enhanced.startswith("Prompt:"):
                    enhanced = enhanced[7:].strip()
                logger.info(f"Prompt tối ưu từ Gemini ({m_mode}): {enhanced[:150]}...")
                return enhanced
    except Exception as e:
        logger.warning(f"Không thể tối ưu prompt qua Gemini: {e}")

    # Fallback dịch sang tiếng Anh qua Google Translate miễn phí để flux-1-schnell luôn hiểu đúng nghĩa
    translated = prompt
    try:
        tr = requests.get(
            "https://translate.googleapis.com/translate_a/single",
            params={"client": "gtx", "sl": "vi", "tl": "en", "dt": "t", "q": prompt},
            timeout=8,
        )
        if tr.ok:
            parts_tr = tr.json()[0]
            translated = "".join(seg[0] for seg in parts_tr if seg and seg[0]).strip() or prompt
    except Exception:
        pass
    style_suffix = STYLE_PROMPTS.get(style, STYLE_PROMPTS["realistic"])
    return f"{translated}, {style_suffix}"

def _save_image_bytes(img_bytes: bytes, ext: str = "png") -> tuple[str, str, int, int]:
    """Lưu file ảnh ra đĩa và trả về (filename, file_path, width, height)."""
    filename = f"kini_{int(time.time())}_{uuid.uuid4().hex[:8]}.{ext}"
    file_path = os.path.join(IMAGES_DIR, filename)
    with open(file_path, "wb") as f:
        f.write(img_bytes)
    w, h = 1024, 1024
    try:
        from PIL import Image
        with Image.open(file_path) as im:
            w, h = im.size
    except Exception:
        pass
    return filename, file_path, w, h


def _generate_with_gemini_native(
    english_prompt: str,
    clean_prompt: str,
    style: str,
    api_key: str,
    ref_image_b64: Optional[str] = None,
    ref_image_mime: str = "image/jpeg",
) -> tuple[Optional[Dict[str, Any]], str]:
    """Tạo ảnh chính chủ Google Gemini Native Image (Nano Banana). Trả về (result_dict, error_message)."""
    if not api_key or not api_key.strip():
        return None, "Chưa cấu hình Google Gemini API Key."

    import base64
    last_err = ""
    gemini_image_models = [
        "gemini-nano-banana-2.1",
        "gemini-3.1-flash-image-preview",
        "gemini-2.5-flash-image",
    ]
    for img_model in gemini_image_models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{img_model}:generateContent?key={api_key.strip()}"
        req_parts = [{"text": english_prompt}]
        if ref_image_b64:
            req_parts.append({"inlineData": {"mimeType": ref_image_mime, "data": ref_image_b64}})
        payload = {
            "contents": [{"parts": req_parts}],
            "generationConfig": {"responseModalities": ["IMAGE", "TEXT"]}
        }
        try:
            r = requests.post(url, json=payload, timeout=45)
            if not r.ok:
                err_msg = f"HTTP {r.status_code}"
                try:
                    err_msg = r.json().get("error", {}).get("message", err_msg)
                except Exception:
                    pass
                last_err = f"{img_model}: {err_msg}"
                logger.warning(f"Gemini Native Image ({img_model}) lỗi: {err_msg}")
                continue
            data = r.json()
            for cand in data.get("candidates", []):
                for part in cand.get("content", {}).get("parts", []):
                    inline = part.get("inlineData") or part.get("inline_data")
                    if inline and inline.get("data"):
                        img_bytes = base64.b64decode(inline["data"])
                        mime = inline.get("mimeType") or inline.get("mime_type") or "image/png"
                        ext = "png" if "png" in mime else "jpg"
                        filename, file_path, w, h = _save_image_bytes(img_bytes, ext=ext)
                        return {
                            "success": True,
                            "filename": filename,
                            "file_path": file_path,
                            "image_url": f"/api/images/{filename}",
                            "prompt": clean_prompt,
                            "optimized_prompt": english_prompt,
                            "style": style,
                            "model_used": f"Google Gemini ({img_model})",
                            "width": w,
                            "height": h
                        }, ""
            last_err = f"{img_model}: Không trả về dữ liệu ảnh."
        except Exception as e:
            last_err = f"{img_model}: {e}"
            logger.warning(f"Gemini Native Image ({img_model}) exception: {e}")
    return None, last_err


def _generate_with_cloudflare(
    english_prompt: str,
    clean_prompt: str,
    style: str,
    cf_account_id: str,
    cf_api_token: str,
) -> tuple[Optional[Dict[str, Any]], str]:
    """Động cơ dự phòng Cloudflare Workers AI (ưu tiên FLUX.2 Dev -> Lucid Origin -> FLUX.2 Klein 9B)."""
    acc = (cf_account_id or "").strip()
    tok = (cf_api_token or "").strip()
    if not acc or not tok:
        return None, "Chưa cấu hình Cloudflare AI dự phòng."

    import base64
    cf_models = [
        "@cf/black-forest-labs/flux-2-dev",
        "@cf/leonardo/lucid-origin",
        "@cf/black-forest-labs/flux-2-klein-9b",
        "@cf/black-forest-labs/flux-1-schnell",
    ]
    last_err = ""
    for cf_model in cf_models:
        url = f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/{cf_model}"
        headers = {"Authorization": f"Bearer {tok}"}
        try:
            if "flux-2-" in cf_model:
                r = requests.post(url, headers=headers, files={"prompt": (None, english_prompt)}, timeout=55)
            else:
                r = requests.post(url, headers={**headers, "Content-Type": "application/json"}, json={"prompt": english_prompt}, timeout=45)
                if not r.ok and "multipart" in r.text.lower():
                    r = requests.post(url, headers=headers, files={"prompt": (None, english_prompt)}, timeout=55)

            if not r.ok:
                err_msg = f"HTTP {r.status_code}"
                try:
                    errs = r.json().get("errors") or []
                    if errs:
                        err_msg = errs[0].get("message", err_msg)
                except Exception:
                    pass
                last_err = f"Cloudflare ({cf_model}): {err_msg}"
                continue

            content_type = (r.headers.get("Content-Type") or "").lower()
            img_bytes = None
            ext = "png"
            if "application/json" in content_type:
                data = r.json()
                b64_img = (data.get("result") or {}).get("image")
                if b64_img:
                    img_bytes = base64.b64decode(b64_img)
                    ext = "jpg"
            elif r.content and len(r.content) > 1000:
                img_bytes = r.content
                ext = "png" if "png" in content_type else "jpg"

            if img_bytes:
                filename, file_path, w, h = _save_image_bytes(img_bytes, ext=ext)
                short_name = cf_model.split("/")[-1]
                return {
                    "success": True,
                    "filename": filename,
                    "file_path": file_path,
                    "image_url": f"/api/images/{filename}",
                    "prompt": clean_prompt,
                    "optimized_prompt": english_prompt,
                    "style": style,
                    "model_used": f"Cloudflare {short_name}",
                    "width": w,
                    "height": h
                }, ""
            last_err = f"Cloudflare ({cf_model}) không trả về ảnh hợp lệ."
        except Exception as e:
            last_err = f"Cloudflare ({cf_model}): {e}"
    return None, last_err or "Cloudflare AI không phản hồi."


def generate_ai_image(
    prompt: str,
    style: str = "realistic",
    width: int = 1024,
    height: int = 1024,
    api_key: str = "",
    cf_account_id: str = "",
    cf_api_token: str = "",
    image_engine: str = "auto",
    client_id: str = "master",
    ref_image_b64: Optional[str] = None,
    ref_image_mime: str = "image/jpeg",
) -> Dict[str, Any]:
    """
    Tạo ảnh AI từ mô tả tiếng Việt hoặc tiếng Anh.
    Mặc định ưu tiên Google Gemini Native Image (Nano Banana) và dự phòng Cloudflare Workers AI.
    Đã loại bỏ hoàn toàn Pollinations / FLUX.1 miễn phí kém chất lượng.
    """
    clean_prompt = prompt.strip()
    if not clean_prompt:
        return {"success": False, "error": "Vui lòng nhập mô tả bức ảnh."}

    # Tự lấy cấu hình Cloudflare dự phòng từ database nếu chưa truyền vào
    if not cf_account_id or not cf_api_token:
        try:
            from . import database
            cf_account_id = cf_account_id or database.get_setting("cf_account_id", "", client_id="master") or os.environ.get("CF_ACCOUNT_ID", "")
            cf_api_token = cf_api_token or database.get_setting("cf_api_token", "", client_id="master") or os.environ.get("CF_API_TOKEN", "")
        except Exception:
            pass

    # 1. Tối ưu hóa Prompt bằng Gemini
    english_prompt = optimize_prompt_with_gemini(clean_prompt, style=style, api_key=api_key, client_id=client_id)

    gemini_err = ""
    cf_err = ""

    # Nếu người dùng chọn ưu tiên Cloudflare trước
    if image_engine == "cloudflare":
        cf_res, cf_err = _generate_with_cloudflare(english_prompt, clean_prompt, style, cf_account_id, cf_api_token)
        if cf_res:
            return cf_res
        native_res, gemini_err = _generate_with_gemini_native(
            english_prompt, clean_prompt, style, api_key,
            ref_image_b64=ref_image_b64, ref_image_mime=ref_image_mime
        )
        if native_res:
            return native_res
    else:
        # Mặc định: Ưu tiên Google Gemini Native Image trước
        native_res, gemini_err = _generate_with_gemini_native(
            english_prompt, clean_prompt, style, api_key,
            ref_image_b64=ref_image_b64, ref_image_mime=ref_image_mime
        )
        if native_res:
            return native_res
        # Dự phòng bằng Cloudflare Workers AI nếu có cấu hình
        if cf_account_id and cf_api_token:
            cf_res, cf_err = _generate_with_cloudflare(english_prompt, clean_prompt, style, cf_account_id, cf_api_token)
            if cf_res:
                return cf_res

    details = []
    if gemini_err:
        details.append(f"Gemini: {gemini_err}")
    if cf_err:
        details.append(cf_err)
    elif not (cf_account_id and cf_api_token):
        details.append("Chưa cấu hình Cloudflare AI dự phòng trong Cài Đặt & API Key")

    return {
        "success": False,
        "error": "Không thể tạo ảnh (" + " | ".join(details) + "). Vui lòng kiểm tra Gemini API Key hoặc thêm Cloudflare AI dự phòng trong mục Cài Đặt."
    }
