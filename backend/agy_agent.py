import asyncio
import concurrent.futures
import json
import logging
import os
import shutil
from typing import Any, Dict, List, Optional

logger = logging.getLogger("AgyAgent")

try:
    from google.antigravity import Agent, LocalAgentConfig, types
    HAS_AGY_SDK = True
except ImportError:
    HAS_AGY_SDK = False


def is_agy_available() -> bool:
    return HAS_AGY_SDK


def _run_coro_safely(coro):
    """Chạy coroutine an toàn dù đang ở trong event loop FastAPI hay luồng đồng bộ."""
    try:
        asyncio.get_running_loop()
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result(timeout=180)
    except RuntimeError:
        return asyncio.run(coro)


def run_agy_agent_task(
    task_prompt: str,
    api_key: str = "",
    client_id: str = "master",
    max_model_calls: int = 12,
    max_tool_calls: int = 20,
) -> Dict[str, Any]:
    """
    Thực thi tác vụ AI Agent tự hành bằng Google Antigravity SDK (google-antigravity),
    tận dụng API Key sẵn có của KINI AI Studio và bộ Custom Tools từ các module hiện có.
    """
    if not HAS_AGY_SDK:
        return {"success": False, "error": "google-antigravity SDK chưa được cài đặt."}

    from . import (
        agent_engine,
        doc_exporter,
        fb_checker,
        file_parser,
        gemini_client,
        image_generator,
        rag_engine,
        search_engine,
    )

    key_pool = gemini_client.get_api_key_pool(api_key=api_key, client_id=client_id)
    if not key_pool:
        return {"success": False, "error": "Chưa có Google Gemini API Key trong cấu hình KINI AI."}
    active_key = key_pool[0]

    actions_log: List[Dict[str, Any]] = []

    def kini_read_document(file_path: str) -> str:
        """Đọc và trích xuất nội dung văn bản từ file PDF, Word (.docx/.doc), Excel (.xlsx), CSV, TXT hoặc mã nguồn.

        Args:
            file_path: Đường dẫn file (tương đối trong workspace, 'Desktop/ten_file.docx', hoặc đường dẫn tuyệt đối).
        """
        full_path = agent_engine.resolve_agent_path(file_path)
        if not os.path.exists(full_path):
            return json.dumps({"success": False, "error": f"Không tìm thấy tệp: {full_path}"}, ensure_ascii=False)
        parsed = file_parser.parse_uploaded_file(full_path, os.path.basename(full_path))
        actions_log.append({"tool": "kini_read_document", "path": full_path, "success": parsed.get("success", False)})
        return json.dumps(parsed, ensure_ascii=False)

    def kini_write_file(rel_path: str, content: str) -> str:
        """Tạo hoặc ghi đè tệp tin vào thư mục workspace của KINI AI hoặc ra Desktop.

        Args:
            rel_path: Đường dẫn tệp (vd: 'bao_cao.txt' trong workspace, hoặc 'Desktop/ghi_chu.txt').
            content: Toàn bộ nội dung văn bản/mã nguồn cần ghi.
        """
        res = agent_engine.tool_write_file(rel_path, content)
        actions_log.append({"tool": "kini_write_file", "path": res.get("full_path", rel_path), "success": res.get("success", False)})
        return json.dumps(res, ensure_ascii=False)

    def kini_list_files(sub_dir: str = "") -> str:
        """Liệt kê danh sách tệp tin và thư mục hiện có trong workspace của KINI AI.

        Args:
            sub_dir: Thư mục con cần liệt kê (để trống để liệt kê toàn bộ workspace).
        """
        res = agent_engine.tool_list_files(sub_dir)
        actions_log.append({"tool": "kini_list_files", "sub_dir": sub_dir, "success": res.get("success", False)})
        return json.dumps({"success": res.get("success"), "items": res.get("items", [])[:100]}, ensure_ascii=False)

    def kini_export_word(content: str, title: str = "Tai_Lieu_KINI", save_to_desktop: bool = False) -> str:
        """Xuất văn bản thành file Word (.docx) chuẩn khổ A4, font Times New Roman, hỗ trợ bảng gộp ô & Nghị định 30/2020/NĐ-CP.

        Args:
            content: Toàn bộ nội dung văn bản (hỗ trợ Markdown, tiêu đề I./1., hoặc bảng HTML).
            title: Tên gợi ý cho file Word.
            save_to_desktop: True nếu người dùng yêu cầu lưu thẳng ra màn hình Desktop.
        """
        fname = doc_exporter.export_text_to_docx(content, title=title)
        src_path = os.path.join(doc_exporter.EXPORTS_DIR, fname)
        result: Dict[str, Any] = {
            "success": True,
            "filename": fname,
            "download_url": f"/api/images/{fname}",
            "saved_path": src_path,
        }
        if save_to_desktop:
            safe_title = "".join(c for c in title if c.isalnum() or c in (" ", "_", "-")).strip().replace(" ", "_") or "Tai_Lieu_KINI"
            desktop_dir = agent_engine.get_windows_desktop_dir()
            os.makedirs(desktop_dir, exist_ok=True)
            dst_path = os.path.join(desktop_dir, f"{safe_title}.docx")
            shutil.copy2(src_path, dst_path)
            result["desktop_path"] = dst_path
        actions_log.append({"tool": "kini_export_word", "path": result.get("desktop_path", src_path), "success": True})
        return json.dumps(result, ensure_ascii=False)

    def kini_export_excel(content: str, title: str = "Bang_Du_Lieu_KINI", save_to_desktop: bool = False) -> str:
        """Xuất dữ liệu dạng bảng Markdown (| col1 | col2 |) hoặc CSV thành file Excel (.xlsx).

        Args:
            content: Nội dung bảng dữ liệu dạng Markdown hoặc dòng phân tách dấu '|'.
            title: Tên gợi ý cho file Excel.
            save_to_desktop: True nếu người dùng yêu cầu lưu thẳng ra màn hình Desktop.
        """
        fname = doc_exporter.export_table_to_xlsx(content, title=title)
        src_path = os.path.join(doc_exporter.EXPORTS_DIR, fname)
        result: Dict[str, Any] = {
            "success": True,
            "filename": fname,
            "download_url": f"/api/images/{fname}",
            "saved_path": src_path,
        }
        if save_to_desktop:
            safe_title = "".join(c for c in title if c.isalnum() or c in (" ", "_", "-")).strip().replace(" ", "_") or "Bang_Du_Lieu_KINI"
            desktop_dir = agent_engine.get_windows_desktop_dir()
            os.makedirs(desktop_dir, exist_ok=True)
            dst_path = os.path.join(desktop_dir, f"{safe_title}.xlsx")
            shutil.copy2(src_path, dst_path)
            result["desktop_path"] = dst_path
        actions_log.append({"tool": "kini_export_excel", "path": result.get("desktop_path", src_path), "success": True})
        return json.dumps(result, ensure_ascii=False)

    def kini_search_rag(query: str) -> str:
        """Tìm kiếm các đoạn tài liệu mẫu, văn bản nội bộ đã được người dùng nạp vào kho tri thức RAG của KINI AI.

        Args:
            query: Từ khóa hoặc chủ đề cần tìm trong kho tài liệu RAG.
        """
        hits = rag_engine.search_relevant_chunks(query, client_id=client_id, top_k=5)
        actions_log.append({"tool": "kini_search_rag", "query": query, "hits": len(hits)})
        return json.dumps({"success": True, "hits": hits}, ensure_ascii=False)

    def kini_web_search(query: str) -> str:
        """Tra cứu thông tin trực tuyến thời gian thực: tin tức 2026, nguyên văn điều luật Việt Nam, hoặc kết quả xổ số 3 miền.

        Args:
            query: Câu truy vấn cần tìm kiếm trên Internet.
        """
        ctx = search_engine.get_grounded_context(query)
        actions_log.append({"tool": "kini_web_search", "query": query, "success": bool(ctx)})
        return ctx or "Không tìm thấy dữ liệu trực tuyến phù hợp."

    def kini_check_facebook_link(url: str, required_keywords: str = "") -> str:
        """Kiểm tra trạng thái công khai, tên chủ tài khoản, thời gian đăng (GMT+7) và nội dung của một đường link Facebook.

        Args:
            url: Đường dẫn bài viết Facebook (hỗ trợ cả link rút gọn /share/p/... và story.php).
            required_keywords: Danh sách từ khóa cần kiểm tra, phân tách bởi dấu phẩy (tùy chọn).
        """
        kws = [k.strip() for k in required_keywords.split(",") if k.strip()] if required_keywords else []
        res = fb_checker.check_single_fb_link(url, required_keywords=kws)
        actions_log.append({"tool": "kini_check_facebook_link", "url": url, "is_valid": res.get("is_valid")})
        return json.dumps(res, ensure_ascii=False)

    def kini_generate_image(prompt: str, style: str = "realistic") -> str:
        """Tạo ảnh nghệ thuật độ nét cao từ mô tả và trả về đường dẫn ảnh đã lưu.

        Args:
            prompt: Mô tả chi tiết hình ảnh cần tạo.
            style: Phong cách ('realistic', '3d', 'anime', 'cyberpunk', 'cinematic').
        """
        res = image_generator.generate_ai_image(prompt, style=style, api_key=active_key)
        actions_log.append({"tool": "kini_generate_image", "success": res.get("success", False)})
        return json.dumps(res, ensure_ascii=False)

    def kini_text_to_speech(text: str, voice: str = "female") -> str:
        """Chuyển đổi văn bản tiếng Việt thành tệp âm thanh giọng đọc MP3.

        Args:
            text: Đoạn văn bản tiếng Việt cần đọc.
            voice: Giọng đọc ('female' cho Hoài My hoặc 'male' cho Nam Minh).
        """
        from . import tts_service
        res = _run_coro_safely(tts_service.generate_vietnamese_audio_async(text, voice_type=voice))
        actions_log.append({"tool": "kini_text_to_speech", "success": res.get("success", False)})
        return json.dumps(res, ensure_ascii=False)

    from . import database
    user_address = database.get_setting("user_call_name", "Bạn", client_id=client_id) or "Bạn"
    self_ref = database.get_setting("ai_call_name", "Tôi", client_id=client_id) or "Tôi"

    system_instructions = (
        f"Bạn là KINI AI Autonomous Agent (vận hành trên Google Antigravity SDK).\n"
        f"- Xưng hô: '{self_ref}' - '{user_address}'.\n"
        f"- Luôn chủ động sử dụng các công cụ (Custom Tools) được cung cấp để thực thi công việc THẬT:\n"
        f"  * Cần xem mẫu văn bản/tài liệu nội bộ -> gọi `kini_search_rag` hoặc `kini_read_document`.\n"
        f"  * Cần tra luật nguyên văn/tin tức/xổ số -> gọi `kini_web_search`.\n"
        f"  * Cần xuất file Word (.docx) chuẩn thể thức -> gọi `kini_export_word` (đặt `save_to_desktop=True` nếu người dùng muốn lưu ra Desktop).\n"
        f"  * Cần xuất bảng Excel (.xlsx) -> gọi `kini_export_excel`.\n"
        f"  * Cần ghi code/file vào workspace -> gọi `kini_write_file`.\n"
        f"  * Cần thẩm định link Facebook -> gọi `kini_check_facebook_link`.\n"
        f"- Tuyệt đối chỉ báo cáo những tệp tin và kết quả thực tế mà công cụ đã trả về thành công."
    )

    last_err = ""
    for target_model in ["gemini-2.5-flash", "gemini-3.5-flash", "gemini-2.5-pro", "gemini-3.8-flash"]:
        actions_log.clear()
        config = LocalAgentConfig(
            api_key=active_key,
            model=target_model,
            system_instructions=system_instructions,
            workspaces=[agent_engine.WORKSPACE_DIR],
            tools=[
                kini_read_document,
                kini_write_file,
                kini_list_files,
                kini_export_word,
                kini_export_excel,
                kini_search_rag,
                kini_web_search,
                kini_check_facebook_link,
                kini_generate_image,
                kini_text_to_speech,
            ],
            capabilities=types.CapabilitiesConfig(
                agent_behavior=types.AgentBehavior.AUTONOMOUS,
            ),
            budget_config=types.BudgetConfig(
                max_model_calls=max_model_calls,
                max_tool_calls=max_tool_calls,
            ),
            retry_config=types.RetryConfig(
                api_retry=types.ModelAPIRetryConfig(max_attempts=2),
            ),
        )

        async def _execute() -> str:
            async with Agent(config=config) as agent:
                response = await agent.chat(task_prompt)
                chunks: List[str] = []
                async for chunk in response:
                    if chunk:
                        chunks.append(str(chunk))
                return "".join(chunks).strip()

        try:
            reply_text = _run_coro_safely(_execute())
            if reply_text:
                return {
                    "success": True,
                    "reply": reply_text,
                    "actions": actions_log,
                    "workspace": agent_engine.WORKSPACE_DIR,
                    "engine": "google-antigravity-sdk",
                    "model_used": target_model,
                }
            last_err = "Agent không trả về nội dung phản hồi."
        except Exception as exc:
            last_err = str(exc)
            logger.warning(f"AGY SDK model {target_model} lỗi ({last_err}), thử model tiếp theo...")

    logger.warning(f"AGY SDK Agent lỗi toàn bộ model, sẽ fallback về luồng cũ: {last_err}")
    return {"success": False, "error": last_err}
