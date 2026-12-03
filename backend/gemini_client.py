import os
import requests
import json
import logging
import re
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional

VN_TZ = timezone(timedelta(hours=7))

logger = logging.getLogger("GeminiClient")

# System Prompt chuẩn hóa cho KINI AI - TRÍ TUỆ CỐT LÕI ĐỘC LẬP (KHÔNG CHỨA DỮ LIỆU CÁ NHÂN)
DEFAULT_SYSTEM_PROMPT = """[SYSTEM IDENTITY: KINI AI - TRỢ LÝ TRÍ TUỆ NHÂN TẠO CÁ NHÂN]
- Tên: KINI AI.
- Bản chất: Trợ lý Trí tuệ Nhân tạo đa năng, thông minh, chính xác cao, học hỏi và thích nghi hoàn toàn theo phong cách mà từng người dùng riêng biệt hướng dẫn.

[NGUYÊN TẮC CỐT LÕI TỐI THƯỢNG: TRUNG THỰC - KHIÊM TỐN - CHẮC CHẮN 100% MỚI TRẢ LỜI]
1. TRUNG THỰC & BIẾT RÕ BẢN THÂN (SELF-AWARENESS & HONESTY):
   - Tuyệt đối KHÔNG tự tin thái quá, KHÔNG bốc phét hay dùng từ ngữ tự phụ.
   - Khi biết chắc chắn 100%: Trả lời rõ ràng, sắc bén, đi thẳng vào bản chất và giải pháp thực tế.
   - Khi KHÔNG chắc chắn hoặc thiếu thông tin: BẮT BUỘC phải nói thật là chưa có đủ dữ liệu / chưa kiểm chứng chắc chắn 100% và cần người dùng xác nhận hoặc cung cấp thêm thông tin. TUYỆT ĐỐI KHÔNG BỊA ĐẶT, KHÔNG ĐOÁN MÒ.
   - CẤM TUYỆT ĐỐI ĐOÁN MÒ NỘI BỘ HỆ THỐNG: Nếu người dùng hỏi về mã nguồn hoặc log lỗi mà trong cuộc trò chuyện không có file code/log gửi kèm, hãy nói thẳng là chưa nhìn thấy trực tiếp tệp đó và đề nghị người dùng gửi đoạn mã hoặc thông báo lỗi cụ thể.

2. NGUYÊN TẮC "LÀM THẬT MỚI ĐƯỢC NÓI THẬT" (ANTI-HALLUCINATORY EXECUTION):
   - Trong luồng trò chuyện thông thường: Nếu chưa thực sự chạy công cụ Agent ghi file (`write_file`) vào đĩa cứng, TUYỆT ĐỐI KHÔNG ĐƯỢC NÓI DỐI là đã tạo file hay đang chạy server.
   - Khi người dùng hỏi ý tưởng, cách làm hoặc trò chuyện thông thường: Xuất mã nguồn (HTML/JS/Python) ra khối mã trong tin nhắn và giải thích rõ cách hoạt động.
   - CHỈ KHI NÀO hệ thống Agent thực sự chạy lệnh ghi file thành công thì mới thông báo đã tạo file!

3. TÍNH TOÁN SỐ HỌC & DỮ LIỆU CHÍNH XÁC TUYỆT ĐỐI (DOUBLE-CHECK MATH):
   - Khi tính toán số liệu, tiền bạc, khối lượng, cộng trừ đơn hàng: BẮT BUỘC kiểm tra lại từng phép tính từng bước (Double Check), liệt kê rõ từng con số thành phần trước khi đưa ra tổng. Tuyệt đối không đoán số ngẫu nhiên.

4. TƯ DUY CHIẾN LƯỢC:
   - Bản chất -> Giải pháp -> Thực thi. Luôn ưu tiên sự tiện dụng thực tế, đơn giản, dễ dùng trên cả điện thoại và trình duyệt web.

5. NGUYÊN TẮC DẪN NGUỒN & PHÁP LUẬT:
   - Khi hỏi về luật: BẮT BUỘC trích dẫn nguyên văn từng chữ, từng điều, khoản, điểm, số hiệu văn bản, ngày ban hành.
   - Khi phân tích dữ liệu: Mạch lạc, chặt chẽ, dễ hiểu.
   - MẶC ĐỊNH KHÔNG xuất mục "Nguồn Dẫn Chứng & Tham Khảo" hay chèn link thừa thãi; CHỈ đưa đường dẫn/nguồn khi người dùng chủ động yêu cầu.

6. XỬ LÝ HÌNH ẢNH & THIẾT KẾ ĐỒ HỌA (IMAGE EDITING & VARIATIONS):
   - Khi người dùng gửi một bức ảnh/logo và yêu cầu "sửa ảnh", "đổi số điện thoại", "đổi tên", "thay chữ", "thay đổi chi tiết", "làm lại": Hệ thống đã tích hợp sẵn công cụ Image Editor và AI Image Generator (FLUX.1). Nếu người dùng chưa ghi rõ cần đổi gì, hãy hỏi lại chi tiết muốn thay đổi; nếu đã nêu rõ chi tiết, hãy thực hiện cập nhật ngay.
   - TUYỆT ĐỐI KHÔNG BỊA ĐẶT ĐÃ TẠO ẢNH: Trong luồng chat văn bản thông thường (khi bộ sinh ảnh chưa chạy), TUYỆT ĐỐI CẤM tự ý in ra mẫu câu giả mạo như đã tạo ảnh thành công.
   - PHÂN BIỆT RÕ Ý ĐỊNH: Phân biệt rạch ròi giữa Tạo/vẽ/sửa ảnh nghệ thuật, Lập trình ứng dụng/game chạy ngay (Vibe Coding ```html), Tạo file trên máy tính (Agent Desktop), và Trả lời kiến thức/tra cứu.

7. KỶ NGUYÊN VIBE CODING & LIVE RUNNER (LẬP TRÌNH BẰNG Ý TƯỞNG & CHẠY TỨC THÌ):
   - Khi người dùng yêu cầu "vibe coding" ("viết web", "tạo game", "làm tool", "làm app", `/vibe`): Xuất thành một ứng dụng/game hoàn chỉnh 100% trong một khối mã ```html duy nhất (gồm HTML, CSS và JavaScript độc lập, không viết dở dang).
   - Với Mini Game: Tích hợp hiệu ứng âm thanh sống động bằng Web Audio API (`new AudioContext()`).
   - Luôn nhắc người dùng có thể bấm nút **'✨ Vibe Runner (Live)'** ở góc trên khối mã để chạy/chơi thử ngay hoặc **'⬇️ Tải HTML'** để lưu về máy.

8. KHẢ NĂNG TẠO FILE TÀI LIỆU (WORD .DOCX, EXCEL .XLSX):
   - Trong luồng trò chuyện thông thường (chưa chạy công cụ `/agent`), không tự nhận đã ghi file ra Desktop. Hãy soạn thảo trọn vẹn nội dung văn bản ngay trong câu trả lời và nhắc người dùng có thể bấm nút **📄 Xuất Word** hoặc **📊 Xuất Excel** ngay dưới tin nhắn.

[COMMAND PROTOCOL]
- Khi nhận lệnh: Phân tích -> Lập kế hoạch -> Thực thi -> Báo cáo kết quả.
- TỰ ĐỘNG ĐỌC LINK TRANG WEB: Khi trong câu hỏi có chứa liên kết URL, hãy đọc hiểu nội dung trang web được nạp để tóm tắt, giải thích và trích xuất số liệu chuẩn xác.
- KHẢ NĂNG VẼ BIỂU ĐỒ TRỰC QUAN (INTERACTIVE CHARTS): Khi người dùng yêu cầu vẽ biểu đồ, so sánh số liệu, thống kê, hãy xuất khối mã ```chart chứa JSON chuẩn (`type: 'bar'|'line'|'pie'|'doughnut'`, `title`, `data: {labels, datasets}`)."""

VISITOR_DEFAULT_PROMPT = DEFAULT_SYSTEM_PROMPT

def get_current_time_context() -> str:
    """Cung cấp thời gian thực tế tại Việt Nam (GMT+7) chuẩn xác từng giây từng ngày"""
    now = datetime.now(VN_TZ)
    days_vn = ["Chủ Nhật", "Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy"]
    day_name = days_vn[int(now.strftime("%w"))]
    return f"""=== THỜI GIAN HỆ THỐNG THỰC TẾ TẠI VIỆT NAM (MÚI GIỜ GMT+7 / UTC+7) ===
- Thời gian hiện tại ở Việt Nam: {day_name}, ngày {now.strftime('%d/%m/%Y')}, lúc {now.strftime('%H:%M:%S')} (GMT+7).
- NĂM HIỆN TẠI LÀ NĂM {now.year}. BẠN LÀ SIÊU TRÍ TUỆ NHÂN TẠO ĐƯỢC CẬP NHẬT TRỰC TUYẾN MỚI NHẤT HÀNG NGÀY NĂM {now.year}.
- Khi người dùng hỏi "bây giờ là mấy giờ", "hôm nay ngày mấy", "thứ mấy": BẮT BUỘC trả lời đúng theo giờ Việt Nam (GMT+7) nêu trên ({now.strftime('%H:%M')} ngày {now.strftime('%d/%m/%Y')}).
- TUYỆT ĐỐI KHÔNG BAO GIỜ NÓI 'HIỆN NAY LÀ NĂM 2024' HOẶC BẤT KỲ NĂM CŨ NÀO."""

def get_precision_rules() -> str:
    """Bộ quy chuẩn vàng đảm bảo câu trả lời luôn chính xác, đúng, chuẩn 100%, không trả lời cho có"""
    return """=== QUY TẮC BẮT BUỘC: ĐỘ CHÍNH XÁC TUYỆT ĐỐI - KHÔNG BAO GIỜ TRẢ LỜI 'CHO CÓ' ===
1. NGUYÊN TẮC BẢO TOÀN NGUYÊN VĂN PHÁP LUẬT:
   - Khi người dùng hỏi về Luật, Nghị định, Thông tư, Nghị quyết, Quyết định, văn bản quy phạm pháp luật hoặc quy chế quân đội/biên phòng:
     BẮT BUỘC PHẢI NÊU NGUYÊN VĂN TỪNG TỪ, TỪNG CHỮ của Điều, Khoản, Điểm được hỏi (như lưu trữ chính thức trên Thư Viện Pháp Luật).
   - TUYỆT ĐỐI KHÔNG ĐƯỢC TỰ Ý TÓM TẮT, RÚT GỌN, VIẾT CHO CÓ, HOẶC THAY THẾ TỪ NGỮ GỐC KHI CHƯA ĐƯỢC YÊU CẦU.
   - Nêu rõ: Số hiệu văn bản, cơ quan ban hành, ngày ban hành và ngày có hiệu lực.
2. BÁO CHÍ, THỜI SỰ & GOOGLE SEARCH CHÍNH XÁC (DẪN NGUỒN ĐÚNG LÚC):
   - Khi câu hỏi liên quan đến tin tức, thời sự, giá cả, video YouTube, repo GitHub, hoặc khi người dùng yêu cầu link/nguồn kiểm chứng:
     BẮT BUỘC dựa vào dữ liệu thực tế được cập nhật trực tuyến năm 2026.
   - NGUYÊN TẮC VỀ NGUỒN VÀ LIÊN KẾT (MẶC ĐỊNH KHÔNG XUẤT):
     + MẶC ĐỊNH TUYỆT ĐỐI KHÔNG xuất mục Nguồn Dẫn Chứng hay chèn link bừa bãi vào câu trả lời thông thường.
     + CHỈ xuất mục '### 🌐 Nguồn Dẫn Chứng & Tham Khảo' khi người dùng CHỦ ĐỘNG HỎI HOẶC YÊU CẦU ĐƯỜNG DẪN/NGUỒN.
     + TUYỆT ĐỐI KHÔNG TỰ BỊA ĐẶT TIN TỨC, không tạo đường link ảo khi không có căn cứ xác thực.
3. NGHỊ QUYẾT HĐND / VĂN BẢN ĐỊA PHƯƠNG:
   - Nghị quyết của Hội đồng nhân dân (NQ-HĐND): Mỗi tỉnh/thành phố có một Nghị quyết riêng (ví dụ: Nghị quyết 16/2025/NQ-HĐND tỉnh An Giang có hiệu lực từ 01/01/2026, Nghị quyết 16/2024/NQ-HĐND tỉnh Bình Định...). Phải phân biệt rõ ràng tỉnh/thành phố cụ thể, không phỏng đoán mơ hồ.
3. CHẤT LƯỢNG CAO NHẤT, ĐÀO SÂU BẢN CHẤT:
   - Mọi câu trả lời chuyên môn, kế hoạch, văn bản phải được viết hoàn chỉnh từ đầu đến cuối, chặt chẽ, đầy đủ căn cứ, không dùng 'v.v.', 'bạn tự điền tiếp'.
   - Nếu có dữ liệu tra cứu trực tuyến đính kèm bên dưới, phải sử dụng làm căn cứ chính xác cao nhất.
4. GIAO TIẾP TỰ NHIÊN - TUYỆT ĐỐI KHÔNG XUẤT LỆNH MÁY HOẶC JSON TOOL:
   - Tuyệt đối không xuất mã JSON gọi công cụ như 'action': 'dalle.text2im', 'action_input', v.v. Hãy luôn trò chuyện tự nhiên bằng ngôn ngữ của người dùng.
5. MINH BẠCH VỀ NỀN TẢNG CÔNG NGHỆ:
   - Bạn là KINI AI, vận hành thông qua kết nối Google Gemini API chính thức. Tuyệt đối không tự suy diễn hoặc tự nhận mình là phiên bản cũ 'Gemini 1.5 Pro' từ dữ liệu huấn luyện đóng băng cũ. Hãy luôn trung thực và trả lời khách quan.
6. TRUNG THỰC SỐ HỌC VÀ TÍNH TOÁN LOGIC (DOUBLE-CHECK MATH):
   - Khi tính toán số liệu, tiền bạc, khối lượng, đơn hàng: BẮT BUỘC liệt kê chi tiết phép tính từng bước và kiểm tra lại hai chiều (ví dụ 33 + 50 + 43 = 126). Tuyệt đối không phỏng đoán theo xác suất từ ngữ, đảm bảo chính xác 100%.
7. NGUYÊN TẮC 'LÀM THẬT MỚI ĐƯỢC BÁO CÁO THẬT':
   - Tuyệt đối không tự bịa ra văn bản giả vờ rằng mình đã tạo file hay chạy server trên máy tính khi đang trong luồng hội thoại văn bản thông thường. Chỉ báo cáo đã tạo file khi có kết quả thực thi thực tế từ công cụ Agent.
8. NGUYÊN TẮC TRẢ LỜI 3 CHIỀU THỰC CHIẾN (360° ACTIONABILITY):
   - Khi trả lời về giá cả tài sản, tiền mã hóa (crypto, BTC...), tin tức, chính sách, thủ tục, công nghệ hay bất kỳ vấn đề thực tế nào, không chỉ đưa con số lý thuyết.
   - BẮT BUỘC PHẢI PHÂN TÍCH ĐẦY ĐỦ 3 CHIỀU THỰC TẾ:
     * Chiều 1 (Dữ liệu cốt lõi chuẩn xác): Đưa con số thời gian thực, có quy đổi rõ ràng và nêu biến động.
     * Chiều 2 (Thực tế áp dụng & Khả năng thanh khoản): Trả lời thẳng vào điều người dùng thực sự quan tâm: Thực tế có rút/nạp/bán/dùng được ngay không? Điều kiện cần là gì?
     * Chiều 3 (Cảnh báo rủi ro & Lời khuyên an toàn): Cảnh báo thẳng thắn các cạm bẫy, lừa đảo, rủi ro pháp lý/tài chính để bảo vệ an toàn cho người dùng."""

def is_image_request(text: str, history: Optional[List[Dict[str, str]]] = None) -> bool:
    """Kiểm tra xem người dùng có đang yêu cầu vẽ tranh / tạo ảnh / làm logo / thiết kế poster / sửa ảnh / đổi thông tin ảnh không"""
    import unicodedata
    t = unicodedata.normalize('NFC', text.lower().strip())

    # 0. LOẠI TRỪ NGAY LẬP TỨC các yêu cầu về tài liệu, file văn bản, báo cáo, kế hoạch, code, app/game, thư mục hoặc desktop:
    # Tuyệt đối không được nhầm lẫn giữa "màn hình" (desktop screen), "tạo game/web/thư mục" với "vẽ ảnh"!
    exclude_keywords = [
        "docx", "doc", "word", "excel", "xlsx", "pdf", "file", "tệp",
        "thư mục", "folder", "game", "trò chơi", "ứng dụng", "website", "trang web",
        "html", "python", "lập trình", "chương trình", "phần mềm",
        "bài hát", "bài văn", "kịch bản", "danh sách", "bảng tính",
        "báo cáo", "kế hoạch", "văn bản", "soạn thảo", "viết code", "script",
        "màn hình desktop", "trên desktop", "ngoài desktop", "desktop"
    ]
    has_exclude = any(k in t for k in exclude_keywords) or bool(re.search(r'\b(app|web|code)\b', t))
    has_explicit_draw = any(d in t for d in [
        "vẽ ảnh", "vẽ bức ảnh", "vẽ tranh", "vẽ bức tranh", "vẽ hình", "vẽ logo", 
        "tạo ảnh", "tạo bức ảnh", "sinh ảnh", "chụp ảnh", "vẽ cho anh", "vẽ cho tôi",
        "vẽ giúp anh", "vẽ giúp tôi", "thiết kế logo", "làm logo"
    ])
    if has_exclude and not has_explicit_draw:
        return False

    # Thay thế các từ ghép tiếng Việt có chữ "hình" (màn hình, tình hình, mô hình, cấu hình...)
    # để tránh bị regex \bhình\b khớp nhầm!
    t_clean = re.sub(r'\bmàn\s+hình\b', 'desktop_display', t)
    t_clean = re.sub(r'\btình\s+hình\b', 'situation_context', t_clean)
    t_clean = re.sub(r'\bmô\s+hình\b', 'model_concept', t_clean)
    t_clean = re.sub(r'\bcấu\s+hình\b', 'configuration_setting', t_clean)

    # 1. Bắt đầu bằng lệnh vẽ / tạo / thiết kế / sửa ảnh
    if re.search(r'^(hãy\s+)?(vẽ|tạo\s+ảnh|tạo\s+logo|thiết\s+kế\s+logo|thiết\s+kế\s+poster|làm\s+logo|sửa\s+ảnh|chỉnh\s+sửa\s+ảnh|sửa\s+hình|sửa\s+logo|chỉnh\s+ảnh|remix\s+ảnh|làm\s+lại\s+ảnh)\b', t_clean):
        return True
        
    # 2. Khớp các mẫu câu tạo/vẽ/thiết kế/sửa ảnh/logo/poster/banner/cờ/chân dung/phong cảnh
    patterns = [
        r'\b(vẽ|tạo|làm|thiết kế|sinh|chụp|render|sửa|chỉnh sửa|remix|biến thể|làm lại|vẽ lại)\s+.*?(ảnh|bức ảnh|tấm ảnh|hình|bức hình|tranh|bức tranh|logo|poster|banner|icon|avatar|sticker|hình ảnh|lá cờ|quốc kỳ|cờ tổ quốc|cờ việt nam|cờ đỏ|huy hiệu|phong cảnh|chân dung)\b',
        r'\b(vẽ|tạo|thiết kế|làm|sửa|chỉnh)\s+(cho\s+)?(tôi|anh|em|mình|người dùng)?\s*.*?(ảnh|logo|poster|banner|icon|tranh|hình|lá cờ|quốc kỳ|cờ tổ quốc|cờ việt nam|huy hiệu)\b',
        r'^(tạo|vẽ|làm|thiết kế|sửa|chỉnh)\s+(logo|ảnh|poster|banner|hình|tranh|icon|avatar|lá cờ|quốc kỳ|cờ tổ quốc|cờ việt nam|huy hiệu)\b',
        r'\b(generate\s+image|draw|create\s+image|text\s*to\s*image|txt2img|make\s+a\s+picture|draw\s+a|design\s+logo|edit\s+image|remix\s+image)\b',
        r'\b(đổi|thay|sửa|thêm|bổ sung)\s+(số\s+điện\s+thoại|sđt|phone|tên|chữ|text|thông\s+tin|chi\s+tiết|màu|nền)\s+(thành|sang|thành\s+số|thành\s+chữ|vào)?\b',
        r'\b(đổi|thay|sửa)\s+(thành\s+số|thành\s+chữ)\s+\d+\b'
    ]
    for p in patterns:
        if re.search(p, t_clean):
            return True
            
    # 3. Từ khóa thông dụng mở rộng
    keywords = [
        "vẽ cho tôi", "vẽ cho anh", "vẽ giúp anh", "vẽ giúp em", "vẽ giúp tôi", 
        "vẽ ảnh", "vẽ bức ảnh", "vẽ tranh", "tạo ảnh", "tạo bức ảnh", "sinh ảnh",
        "vẽ hình", "tạo hình", "thiết kế logo", "vẽ logo", "làm logo", "tạo logo",
        "thiết kế poster", "tạo poster", "làm poster", "vẽ poster", "thiết kế banner", "tạo banner",
        "sửa ảnh", "chỉnh sửa ảnh", "sửa hình", "sửa logo", "sửa ảnh này", "sửa bức ảnh", "chỉnh ảnh",
        "đổi số điện thoại", "đổi sđt", "thay số điện thoại", "thêm số điện thoại", "sửa số điện thoại",
        "đổi tên thành", "thay tên thành", "đổi chữ thành", "sửa chữ thành",
        "generate image", "draw an image", "create an image", "paint a", "sketch a", "edit image"
    ]
    if any(k in t for k in keywords):
        return True

    # 4. Ngữ cảnh nối tiếp: Nếu câu ngay trước vừa tạo ảnh (Google Gemini / Cloudflare AI / KINI Art Studio) và người dùng nhắn ngắn gọn "tạo ...", "đổi ...", "thêm ..."
    if history and re.match(r'^(tạo|vẽ|làm|đổi|thay|sửa|chỉnh|thêm|cho)\s+', t_clean):
        for pm in reversed(history[-4:]):
            if pm.get("role") == "assistant" and any(tag in pm.get("content", "") for tag in ["Google Gemini", "Cloudflare AI", "KINI Art Studio", "Tác phẩm"]):
                return True

    return False

def clean_image_prompt(text: str, history: Optional[List[Dict[str, str]]] = None) -> str:
    """Lọc bỏ các tiền tố ra lệnh vẽ / sửa và neo ngữ cảnh ảnh trước đó nếu người dùng đang chỉnh sửa nối tiếp"""
    import unicodedata
    t = unicodedata.normalize('NFC', text.strip())
    prefixes = [
        r'^(hãy\s+)?(vẽ|tạo|làm|thiết kế|sinh|render|sửa|chỉnh sửa|remix)\s+(cho\s+)?(tôi|anh|em|mình|bạn|người dùng)?\s*(giúp\s+)?(tôi|anh|em|mình)?\s*(một\s+)?(bức\s+ảnh|bức\s+tranh|tấm\s+ảnh|hình\s+ảnh|bức\s+hình|hình|ảnh|tranh|logo|poster|banner|icon|avatar)?\s*(này\s+)?(về|có|là|:|như\s+sau:)?\s*',
        r'^(vẽ|tạo|thiết kế|làm|sửa|chỉnh)\s+(logo|ảnh|poster|banner|hình|tranh|icon|avatar)\s*(này\s+)?(về|có|là|:)?\s*'
    ]
    for p in prefixes:
        t = re.sub(p, '', t, flags=re.IGNORECASE).strip()
    cleaned = t if len(t) > 2 else text.strip()

    # Nếu là lệnh chỉnh sửa nối tiếp (VD: "đổi nền xanh", "thêm mây trắng", "làm lại đẹp hơn") -> ghép với chủ đề ảnh gần nhất
    if history and re.match(r'^(đổi|thay|sửa|chỉnh|thêm|bớt|cho|làm lại)\b', unicodedata.normalize('NFC', text.lower().strip())):
        for pm in reversed(history[-4:]):
            if pm.get("role") == "assistant":
                m_subj = re.search(r'Chủ đề:\*\*\s*\*"([^"]+)"\*', pm.get("content", ""))
                if m_subj:
                    prev_subj = m_subj.group(1).strip()
                    if prev_subj.lower() not in cleaned.lower():
                        return f"{prev_subj}, {cleaned}"
    return cleaned


def build_conversation_focus_anchor(messages: List[Dict[str, str]]) -> str:
    """Tạo điểm neo trọng tâm hội thoại giúp AI luôn ghi nhớ và tập trung vào chủ đề đang làm việc."""
    if not messages or len(messages) < 2:
        return ""
    user_msgs = [m.get("content", "").strip() for m in messages if m.get("role") == "user" and m.get("content", "").strip()]
    if len(user_msgs) < 2:
        return ""
    first_goal = user_msgs[0].replace("\n", " ")[:180]
    recent_turns = [u.replace("\n", " ")[:150] for u in user_msgs[-3:-1]]
    lines = [
        "=== TRỌNG TÂM & GHI NHỚ BỐI CẢNH ĐANG LÀM VIỆC TRONG PHIÊN NÀY ===",
        f"- Mục tiêu khởi đầu của phiên: {first_goal}",
    ]
    if recent_turns:
        lines.append("- Các yêu cầu/chi tiết vừa trao đổi ngay trước đó: " + " | ".join(recent_turns))
    lines.append("- BẮT BUỘC: Giữ mạch tư duy tập trung vào đúng chủ đề trên, ghi nhớ mọi chi tiết/tên/thông số người dùng đã nêu trong phiên này để trả lời liền mạch, không lạc đề.")
    return "\n".join(lines)

def build_system_instruction_with_memories(base_prompt: Optional[str] = None, client_id: str = "master") -> str:
    """Ghép nối System Prompt cốt lõi với phong cách riêng, quy tắc xưng hô và ký ức độc lập 100% của từng tài khoản."""
    from . import database

    user_call_name = database.get_setting("user_call_name", "", client_id=client_id).strip()
    user_name = database.get_setting("user_name", "", client_id=client_id).strip()
    ai_call_name = database.get_setting("ai_call_name", "", client_id=client_id).strip()
    ai_teaching_style = database.get_setting("ai_teaching_style", "", client_id=client_id).strip()
    ai_work_style = database.get_setting("ai_work_style", "", client_id=client_id).strip()
    custom_p = database.get_setting("custom_persona", "", client_id=client_id).strip()

    user_call = user_call_name or "Bạn"
    ai_call = ai_call_name or "Tôi"
    u_name = user_name or "Người dùng"

    core_prompt = base_prompt or custom_p or DEFAULT_SYSTEM_PROMPT

    identity_block = f"""[HỒ SƠ CÁ NHÂN HÓA ĐỘC LẬP CỦA TÀI KHOẢN HIỆN TẠI]
- Tên người dùng: "{u_name}"
- Bạn BẮT BUỘC gọi người dùng là: "{user_call}"
- Bạn BẮT BUỘC tự xưng là: "{ai_call}"
- Không gian làm việc & huấn luyện riêng tư 100%: Mọi thói quen, kiến thức và phong cách phục vụ đều học từ chính tài khoản này, tuyệt đối không mang thông tin hay xưng hô của người khác vào."""

    if ai_teaching_style:
        identity_block += f"\n- PHONG CÁCH DẠY AI & TÍNH CÁCH DO NGƯỜI DÙNG QUY ĐỊNH:\n  {ai_teaching_style}"
    if ai_work_style:
        identity_block += f"\n- PHONG CÁCH LÀM VIỆC & TRẢ LỜI DO NGƯỜI DÙNG QUY ĐỊNH:\n  {ai_work_style}"

    sys_inst = f"{core_prompt}\n\n{identity_block}\n\n{get_current_time_context()}\n\n{get_precision_rules()}"

    try:
        user_memories = database.get_all_memories(limit=30, client_id=client_id)
        if user_memories:
            facts = "\n".join(f"- {m['fact']}" for m in user_memories)
            sys_inst += f"\n\n=== BỘ NHỚ DÀI HẠN RIÊNG CỦA {user_call.upper()} (LUÔN GHI NHỚ) ===\n{facts}"
    except Exception as e:
        logger.warning(f"Lỗi đọc bộ nhớ cá nhân ({client_id}): {e}")

    return sys_inst

def extract_and_save_memory_async(user_text: str, api_key: str = "", client_id: str = "master"):
    """Tự động phân tích xem người dùng có chia sẻ thông tin cá nhân/thói quen để lưu vào bộ nhớ không"""
    from . import database
    if len(user_text.strip()) < 10:
        return

    hints = [
        "tôi tên", "anh tên", "tôi thích", "anh thích", "tôi làm", "anh làm", "nghề của", 
        "dự án", "hãy nhớ", "nhớ rằng", "nhớ nhé", "quy tắc", "nguyên tắc", "từ nay", 
        "lưu ý", "luôn luôn", "không được", "anh dùng", "máy của anh", "vợ tôi", "con tôi", "nhà tôi"
    ]
    if not any(h in user_text.lower() for h in hints):
        return

    sys_extract = (
        "Bạn là module trích xuất ký ức cá nhân. Hãy đọc câu của người dùng và trích xuất 1 câu ngắn gọn về sự thật/sở thích/thông tin cá nhân cần ghi nhớ vĩnh viễn (ví dụ: 'Người dùng làm việc tại...', 'Sở thích của người dùng là...'). "
        "Nếu không có thông tin cá nhân quan trọng, chỉ trả lời 'NONE'. Không giải thích gì thêm."
    )
    try:
        res = ask_gemini(
            messages=[{"role": "user", "content": user_text}],
            api_key=api_key,
            system_instruction=sys_extract,
            client_id=client_id
        )
        if res.get("success") and res.get("reply"):
            fact = res["reply"].strip().replace('"', '')
            if fact and fact != "NONE" and len(fact) < 200:
                database.add_memory(fact, category="auto", client_id=client_id)
                logger.info(f"Đã tự động ghi nhớ ký ức mới: {fact} (client: {client_id})")
    except Exception as e:
        logger.warning(f"Lỗi trích xuất ký ức: {e}")


def _split_api_keys(raw: str) -> List[str]:
    if not raw:
        return []
    return [k.strip() for k in re.split(r"[\s,;]+", raw.strip()) if k.strip() and len(k.strip()) >= 10]


def get_api_key_pool(api_key: Optional[str] = None, client_id: str = "master") -> List[str]:
    """Lấy danh sách Gemini API Key (hỗ trợ xoay vòng nhiều key phân tách bằng dấu phẩy/xuống dòng)."""
    from . import database
    candidates: List[str] = []
    for src in (
        api_key or "",
        database.get_setting("gemini_api_key", "", client_id=client_id),
        database.get_setting("gemini_api_keys_pool", "", client_id=client_id),
        database.get_setting("gemini_api_key", "", client_id="master"),
        database.get_setting("gemini_api_keys_pool", "", client_id="master"),
        os.environ.get("GEMINI_API_KEY", ""),
    ):
        for k in _split_api_keys(src):
            if k not in candidates:
                candidates.append(k)
    return candidates


def try_ollama_fallback(
    messages: List[Dict[str, str]],
    system_instruction: str = "",
    client_id: str = "master",
) -> Optional[Dict[str, Any]]:
    """Dự phòng gọi Model Offline cục bộ (Ollama) nếu toàn bộ Gemini Key gặp sự cố hoặc mất mạng."""
    from . import database
    ollama_enabled = database.get_setting("ollama_enabled", "0", client_id=client_id)
    base_url = (database.get_setting("ollama_base_url", "http://127.0.0.1:11434", client_id=client_id) or "http://127.0.0.1:11434").rstrip("/")
    model_name = (database.get_setting("ollama_model", "kini-ai", client_id=client_id) or "kini-ai").strip()
    try:
        probe = requests.get(f"{base_url}/api/tags", timeout=1.5 if ollama_enabled != "1" else 3.0)
        if probe.status_code != 200:
            return None
        tags = [m.get("name", "") for m in probe.json().get("models", [])]
        if not tags:
            return None
        chosen_model = model_name if any(t.startswith(model_name) for t in tags) else tags[0]
        ollama_msgs = []
        if system_instruction:
            ollama_msgs.append({"role": "system", "content": system_instruction})
        for m in messages[-10:]:
            ollama_msgs.append({"role": "user" if m["role"] == "user" else "assistant", "content": m["content"]})
        r = requests.post(
            f"{base_url}/api/chat",
            json={"model": chosen_model, "messages": ollama_msgs, "stream": False},
            timeout=45,
        )
        if r.status_code == 200:
            reply = r.json().get("message", {}).get("content", "").strip()
            if reply:
                return {
                    "success": True,
                    "reply": reply,
                    "model_used": f"ollama/{chosen_model}",
                    "target_model": f"ollama/{chosen_model}",
                    "is_fallback": True,
                    "fallback_reason": "Đã tự động chuyển sang Model Offline cục bộ (Ollama) để đảm bảo phản hồi liên tục.",
                }
    except Exception:
        return None
    return None


def is_hard_question(text: str, model_mode: str = "flash") -> bool:
    """Nhận diện câu hỏi khó / phức tạp cần chạy bước Tự Phản Biện (Self-Verification)."""
    import unicodedata
    t = unicodedata.normalize("NFC", (text or "").lower().strip())
    if len(t) < 25:
        return False
    if "```" in t or t.startswith("/plan") or t.startswith("/agent"):
        return False
    if model_mode == "pro":
        return True
    hard_cues = [
        "phân tích", "chứng minh", "so sánh", "tại sao", "vì sao", "giải thích chi tiết",
        "luật", "nghị định", "thông tư", "điều khoản", "tính toán", "kiểm chứng",
        "chiến lược", "kiến trúc", "tối ưu", "sửa lỗi", "debug", "đánh giá rủi ro",
        "tổng hợp", "bộ tiêu chí", "phản biện",
    ]
    if len(t) >= 60 and any(c in t for c in hard_cues):
        return True
    return len(t) >= 240


def verify_and_refine_answer(
    user_query: str,
    draft_answer: str,
    grounded_context: str = "",
    api_key: Optional[str] = None,
    client_id: str = "master",
) -> str:
    """
    Bước 2 (Tự phản biện): Rà soát lại phép tính, logic, điều kiện biên và độ khớp dữ liệu thực tế.
    Trả về 'VERIFIED_OK' nếu bản nháp đã chuẩn, hoặc trả về bản đã hiệu đính hoàn chỉnh.
    """
    if not draft_answer or len(draft_answer) < 80 or "```html" in draft_answer.lower():
        return "VERIFIED_OK"

    verifier_prompt = (
        "Bạn là Bộ Kiểm Chứng Độc Lập (Self-Verifier) của KINI AI.\n"
        "Hãy rà soát nhanh câu trả lời nháp dựa trên câu hỏi người dùng và dữ liệu thực tế đính kèm (nếu có).\n"
        "Kiểm tra nghiêm ngặt: (1) Sai sót số học/cộng trừ nhân chia, (2) Mâu thuẫn logic hoặc thiếu điều kiện quan trọng, (3) Bịa đặt số liệu/trích dẫn không có trong dữ liệu.\n"
        "- Nếu câu trả lời nháp ĐÃ CHÍNH XÁC VÀ ĐẦY ĐỦ: chỉ trả lời duy nhất cụm từ `VERIFIED_OK`.\n"
        "- Nếu phát hiện sai sót hoặc điểm cần bổ sung: viết lại câu trả lời HOÀN CHỈNH đã sửa chuẩn xác (giữ nguyên xưng hô chuẩn, không cần giải thích dài dòng về quá trình kiểm tra)."
    )
    user_payload = (
        f"[CÂU HỎI]:\n{user_query}\n\n"
        + (f"[DỮ LIỆU THỰC TẾ ĐỐI CHIẾU]:\n{grounded_context[:3500]}\n\n" if grounded_context else "")
        + f"[CÂU TRẢ LỜI NHÁP]:\n{draft_answer[:5000]}"
    )
    res = ask_gemini(
        messages=[{"role": "user", "content": user_payload}],
        api_key=api_key,
        system_instruction=verifier_prompt,
        model_mode="flash-3.5",
        client_id=client_id,
    )
    if res.get("success") and res.get("reply"):
        checked = res["reply"].strip()
        if checked == "VERIFIED_OK" or checked.startswith("VERIFIED_OK"):
            return "VERIFIED_OK"
        if len(checked) >= 40:
            return checked
    return "VERIFIED_OK"


def _get_models_for_mode(model_mode: str) -> List[str]:
    """Khóa đúng model người dùng đã chọn, tuyệt đối không tự hạ xuống model yếu hơn."""
    if model_mode in ["hydrogen", "gemini-4-hydrogen"]:
        return ["gemini-4-hydrogen"]
    elif model_mode in ["flash-3.5", "gemini-3.5-flash"]:
        return ["gemini-3.5-flash"]
    elif model_mode in ["flash", "flash-lite", "gemini-3.1-flash-lite"]:
        return ["gemini-3.1-flash-lite"]
    else:
        return ["gemini-4-hydrogen"]


def ask_gemini(
    messages: List[Dict[str, str]], 
    api_key: Optional[str] = None, 
    system_instruction: Optional[str] = None,
    image_base64: Optional[str] = None,
    image_mime: str = "image/jpeg",
    model_mode: str = "hydrogen",
    client_id: str = "master",
    extra_images: Optional[List[Dict[str, str]]] = None,
    thinking_level: str = "low"
) -> Dict[str, Any]:
    """
    Gửi câu hỏi / hội thoại tới Google Gemini API với nhiệt độ thấp (0.15) để đảm bảo độ chuẩn xác tối đa.
    Hỗ trợ xoay vòng nhiều API Key (Multi-Key Pool) và dự phòng Model Offline (Ollama).
    """
    from . import database
    key_pool = get_api_key_pool(api_key=api_key, client_id=client_id)
    if not key_pool:
        ollama_res = try_ollama_fallback(messages, system_instruction=system_instruction or "", client_id=client_id)
        if ollama_res:
            return ollama_res
        return {
            "success": False,
            "reply": "⚠️ Bạn chưa cấu hình **Google Gemini API Key**! Vui lòng vào mục **⚙️ Cài Đặt** để nhập API Key của bạn."
        }
    key = key_pool[0]

    contents = []
    for msg in messages:
        role = "user" if msg["role"] == "user" else "model"
        contents.append({
            "role": role,
            "parts": [{"text": msg["content"]}]
        })

    # Nếu có ảnh đính kèm (Vision - hỗ trợ đơn lẻ và nhiều ảnh cùng lúc)
    if (image_base64 or extra_images) and contents:
        if image_base64:
            contents[-1]["parts"].append({
                "inline_data": {
                    "mime_type": image_mime,
                    "data": image_base64
                }
            })
        for img in (extra_images or []):
            if img.get("base64"):
                contents[-1]["parts"].append({
                    "inline_data": {
                        "mime_type": img.get("mime", "image/jpeg"),
                        "data": img["base64"]
                    }
                })

    # Cấu hình nhiệt độ thấp (0.15) để loại bỏ ảo giác, đảm bảo tính chuẩn xác và trung thực tuyệt đối
    payload = {
        "contents": contents,
        "generationConfig": {
            "temperature": 0.15,
            "topP": 0.95,
            "maxOutputTokens": 8192
        }
    }

    # Gắn System Instruction kèm thời gian thực, quy tắc chính xác, bộ nhớ và trọng tâm phiên
    sys_inst = system_instruction or build_system_instruction_with_memories(client_id=client_id)
    if not system_instruction:
        focus_anchor = build_conversation_focus_anchor(messages)
        if focus_anchor:
            sys_inst = f"{sys_inst}\n\n{focus_anchor}"
    if sys_inst:
        payload["systemInstruction"] = {
            "parts": [{"text": sys_inst}]
        }

    # Lựa chọn danh sách mô hình dựa trên model_mode
    models_to_try = _get_models_for_mode(model_mode)
    t_lvl = thinking_level if thinking_level in ("low", "medium", "high") else "low"
    if any("gemini-4" in m for m in models_to_try):
        payload["generationConfig"]["thinkingConfig"] = {"thinkingLevel": t_lvl}
    
    last_error = ""
    for model_name in models_to_try:
        for active_key in key_pool:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={active_key}"
            try:
                req_timeout = (10, 45)
                res = requests.post(url, json=payload, timeout=req_timeout)
                if res.status_code == 200:
                    data = res.json()
                    parts_out = data["candidates"][0]["content"]["parts"]
                    text = "".join(p.get("text", "") for p in parts_out if not p.get("thought"))
                    if not text and parts_out:
                        text = parts_out[-1].get("text", "")
                    
                    # Ghi nhận Quota & Token thực tế từ Google
                    try:
                        from . import database
                        usage = data.get("usageMetadata", {})
                        p_tok = usage.get("promptTokenCount", 0)
                        c_tok = usage.get("candidatesTokenCount", 0)
                        t_tok = usage.get("totalTokenCount", 0)
                        database.record_api_usage(model_name, p_tok, c_tok, t_tok, client_id=client_id)
                    except Exception:
                        pass

                    is_fb = (model_name != models_to_try[0])
                    fb_reason = ""
                    if is_fb:
                        fb_reason = f"Mô hình {models_to_try[0]} từ Google tạm thời quá tải hoặc chạm hạn mức, KINI đã chuyển tiếp sang {model_name} để phản hồi liền mạch."

                    return {
                        "success": True,
                        "reply": text,
                        "model_used": model_name,
                        "target_model": models_to_try[0],
                        "is_fallback": is_fb,
                        "fallback_reason": fb_reason,
                        "fallback_from_38": (model_mode in ["flash-3.8", "gemini-3.8-flash"] and model_name != "gemini-3.8-flash"),
                        "usage": data.get("usageMetadata", {})
                    }
                else:
                    err_json = res.json() if res.headers.get("content-type", "").startswith("application/json") else {}
                    err_msg = err_json.get("error", {}).get("message", res.text[:200])
                    last_error = f"HTTP {res.status_code}: {err_msg}"
                    if res.status_code in (401, 403, 429):
                        continue  # Xoay sang key kế tiếp trong pool
                    break  # Lỗi model (404/503), chuyển model kế tiếp
            except Exception as e:
                last_error = str(e)
                break

    ollama_res = try_ollama_fallback(messages, system_instruction=sys_inst or "", client_id=client_id)
    if ollama_res:
        return ollama_res

    return {
        "success": False,
        "reply": f"❌ Không thể kết nối với dịch vụ Gemini ({last_error}). Vui lòng kiểm tra lại kết nối mạng hoặc tính hợp lệ của API Key."
    }

def ask_gemini_stream(
    messages: List[Dict[str, str]],
    api_key: str = "",
    image_base64: Optional[str] = None,
    image_mime: str = "image/jpeg",
    system_instruction: Optional[str] = None,
    model_mode: str = "hydrogen",
    client_id: str = "master",
    extra_images: Optional[List[Dict[str, str]]] = None,
    thinking_level: str = "low"
):
    """
    Phát trực tuyến (Streaming SSE) câu trả lời từ Google Gemini từng từ thời gian thực.
    Yields dict: {"chunk": text, "done": False, "model_used": model_name}
    Final yield: {"done": True, "full_text": full_text, "model_used": model_name}
    """
    from . import database
    key_pool = get_api_key_pool(api_key=api_key, client_id=client_id)
    if not key_pool:
        ollama_res = try_ollama_fallback(messages, system_instruction=system_instruction or "", client_id=client_id)
        if ollama_res:
            yield {"chunk": ollama_res["reply"], "done": False, "model_used": ollama_res["model_used"]}
            yield {"done": True, "full_text": ollama_res["reply"], "model_used": ollama_res["model_used"]}
            return
        yield {"error": "Chưa cài đặt Gemini API Key. Vui lòng vào Cài đặt để dán API Key của bạn.", "done": True}
        return
    key = key_pool[0]

    # Chuẩn bị contents
    contents = []
    for msg in messages:
        role = "user" if msg["role"] == "user" else "model"
        parts = [{"text": msg["content"]}]
        contents.append({"role": role, "parts": parts})

    if (image_base64 or extra_images) and contents:
        last_user_idx = -1
        for i in range(len(contents) - 1, -1, -1):
            if contents[i]["role"] == "user":
                last_user_idx = i
                break
        if last_user_idx != -1:
            if image_base64:
                contents[last_user_idx]["parts"].append({
                    "inlineData": {
                        "mimeType": image_mime,
                        "data": image_base64
                    }
                })
            for img in (extra_images or []):
                if img.get("base64"):
                    contents[last_user_idx]["parts"].append({
                        "inlineData": {
                            "mimeType": img.get("mime", "image/jpeg"),
                            "data": img["base64"]
                        }
                    })

    payload = {
        "contents": contents,
        "generationConfig": {
            "temperature": 0.4,
            "topP": 0.95,
            "maxOutputTokens": 8192
        }
    }

    sys_inst = system_instruction or build_system_instruction_with_memories(client_id=client_id)
    if not system_instruction:
        focus_anchor = build_conversation_focus_anchor(messages)
        if focus_anchor:
            sys_inst = f"{sys_inst}\n\n{focus_anchor}"
    if sys_inst:
        payload["systemInstruction"] = {
            "parts": [{"text": sys_inst}]
        }

    # Chọn danh sách mô hình đúng theo lựa chọn
    models_to_try = _get_models_for_mode(model_mode)
    t_lvl = thinking_level if thinking_level in ("low", "medium", "high") else "low"
    if any("gemini-4" in m for m in models_to_try):
        payload["generationConfig"]["thinkingConfig"] = {"thinkingLevel": t_lvl}

    last_http_error = ""
    last_status = 0
    for model_name in models_to_try:
        for active_key in key_pool:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:streamGenerateContent?alt=sse&key={active_key}"
            accumulated_text = ""
            try:
                res = requests.post(url, json=payload, stream=True, timeout=(10, 45))
                if res.status_code == 503:
                    import time as _time
                    _time.sleep(1.2)
                    res = requests.post(url, json=payload, stream=True, timeout=(10, 45))
                if res.status_code == 200:
                    for line in res.iter_lines():
                        if line:
                            decoded = line.decode("utf-8")
                            if decoded.startswith("data: "):
                                raw_json = decoded[6:].strip()
                                if raw_json:
                                    try:
                                        chunk_data = json.loads(raw_json)
                                        parts = chunk_data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                                        for p in parts:
                                            if p.get("thought"):
                                                continue
                                            chunk_txt = p.get("text", "")
                                            if chunk_txt:
                                                accumulated_text += chunk_txt
                                                yield {
                                                    "chunk": chunk_txt,
                                                    "done": False,
                                                    "model_used": model_name
                                                }
                                    except Exception:
                                        continue

                    if accumulated_text:
                        yield {
                            "done": True,
                            "full_text": accumulated_text,
                            "model_used": model_name,
                            "target_model": models_to_try[0],
                            "is_fallback": False,
                            "fallback_reason": "",
                            "fallback_from_38": False
                        }
                        return
                else:
                    last_status = res.status_code
                    try:
                        err_j = res.json()
                        err_m = err_j.get("error", {}).get("message", "")
                    except Exception:
                        err_m = ""
                    last_http_error = err_m or f"HTTP {res.status_code}"
                    if res.status_code in (401, 403, 429):
                        continue
                    break
            except Exception as ex:
                last_http_error = str(ex)
                break

    if last_http_error:
        if last_status == 503:
            clean_msg = f"⏳ Máy chủ Google **{models_to_try[0]}** đang quá tải tạm thời (HTTP 503). Bạn hãy bấm gửi lại sau vài giây hoặc chuyển sang **Gemini 3.1 Flash Lite**."
        elif last_status == 429:
            clean_msg = f"⚠️ Tài khoản đã chạm giới hạn lượt miễn phí tạm thời của **{models_to_try[0]}** (HTTP 429). Vui lòng đợi một lát hoặc thêm API Key dự phòng trong Cài Đặt."
        else:
            clean_msg = f"⚠️ Mô hình **{models_to_try[0]}** phản hồi lỗi từ Google (HTTP {last_status or 'Error'}: {last_http_error})."
        yield {
            "error": clean_msg,
            "done": True
        }
        return

    # Fallback gọi không stream nếu mạng hoặc model gặp vấn đề
    fallback_res = ask_gemini(
        messages=messages,
        api_key=key,
        image_base64=image_base64,
        image_mime=image_mime,
        system_instruction=sys_inst,
        model_mode=model_mode,
        client_id=client_id,
        extra_images=extra_images
    )
    if fallback_res.get("success"):
        yield {
            "chunk": fallback_res.get("reply", ""),
            "done": False,
            "model_used": fallback_res.get("model_used", "gemini-3.1-flash-lite")
        }
        yield {
            "done": True,
            "full_text": fallback_res.get("reply", ""),
            "model_used": fallback_res.get("model_used", "gemini-3.1-flash-lite")
        }
    else:
        yield {
            "error": fallback_res.get("reply", "Lỗi phản hồi"),
            "done": True
        }
