import io
import os
import re
import urllib.parse
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

import requests
from bs4 import BeautifulSoup


FB_DOMAINS = ("facebook.com", "fb.com", "fb.watch")


def _is_fb_unavailable_text(txt: str) -> bool:
    low = (txt or "").lower()
    return any(
        k in low
        for k in [
            "bài viết này trên facebook không còn nữa",
            "nội dung này hiện không khả dụng",
            "this content isn't available",
            "content isn't available right now",
            "liên kết bạn đã theo dõi có thể bị hỏng",
            "the link you followed may be broken",
            "video không khả dụng",
            "video này có thể không tồn tại",
            "this video isn't available",
        ]
    )


def is_facebook_url(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(url.strip())
        host = (parsed.netloc or "").lower()
        return any(host == d or host.endswith("." + d) for d in FB_DOMAINS)
    except Exception:
        return False


def detect_platform(url: str) -> str:
    try:
        host = (urllib.parse.urlparse(url.strip()).netloc or "").lower()
        if any(host == d or host.endswith("." + d) for d in FB_DOMAINS):
            return "Facebook"
        if "youtube.com" in host or "youtu.be" in host:
            return "YouTube"
        if "tiktok.com" in host:
            return "TikTok"
        if "instagram.com" in host:
            return "Instagram"
        if "threads.com" in host or "threads.net" in host:
            return "Threads"
        if "zalo.me" in host:
            return "Zalo"
        return host.replace("www.", "") or "Website"
    except Exception:
        return "Website"


def extract_account_id(url: str, canonical_url: str = "") -> str:
    for candidate in (canonical_url, url):
        if not candidate:
            continue
        parsed = urllib.parse.urlparse(candidate)
        qs = urllib.parse.parse_qs(parsed.query)
        if "id" in qs and qs["id"]:
            return qs["id"][0]
        m = re.search(r"facebook\.com/(?:people/[^/]+/)?([A-Za-z0-9._-]+)/(?:posts|videos|photos|reel)", candidate)
        if m and m.group(1) not in ("story.php", "permalink.php", "watch", "share"):
            return m.group(1)
        m2 = re.search(r"facebook\.com/([A-Za-z0-9._-]+)$", candidate.rstrip("/"))
        if m2 and m2.group(1) not in ("story.php", "permalink.php", "watch", "share"):
            return m2.group(1)
    return ""


def extract_post_dates(text: str) -> List[str]:
    if not text:
        return []
    found: List[str] = []
    for m in re.finditer(r"\b(\d{1,2})[/-](\d{1,2})[/-](20\d{2})\b", text):
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= d <= 31 and 1 <= mo <= 12:
            found.append(f"{d:02d}/{mo:02d}/{y}")
    if not found:
        for m in re.finditer(r"\bng[aà]y\s+(\d{1,2})\s+th[aá]ng\s+(\d{1,2})(?:\s+n[aă]m\s+(20\d{2}))?\b", text, re.IGNORECASE):
            d, mo = int(m.group(1)), int(m.group(2))
            y = m.group(3)
            if 1 <= d <= 31 and 1 <= mo <= 12:
                found.append(f"{d:02d}/{mo:02d}/{y}" if y else f"{d:02d}/{mo:02d}")
    return found


def _parse_vn_date(date_str: str) -> Optional[datetime]:
    token = (date_str or "").strip().split(" ")[0]
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(token, fmt)
        except Exception:
            continue
    return None


def fetch_facebook_via_embed(raw_url: str) -> Optional[Dict[str, Any]]:
    clean_href = re.sub(r"^(https?://[^/]+/[^/?#]+/posts)/[^/?#]+/(\d+/?)(?:[?#].*)?$", r"\1/\2", (raw_url or "").strip())
    if not clean_href:
        clean_href = raw_url
    ua_list = [
        "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    ]
    endpoints = [
        f"https://www.facebook.com/plugins/post.php?href={urllib.parse.quote(clean_href, safe='')}",
        f"https://www.facebook.com/plugins/video.php?href={urllib.parse.quote(clean_href, safe='')}",
    ]
    for ep in endpoints:
        for clean_ua in ua_list:
            headers = {
                "User-Agent": clean_ua,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.8",
            }
            try:
                r = requests.get(ep, headers=headers, timeout=10)
                if r.status_code != 200 or len(r.text) < 500:
                    continue
                soup = BeautifulSoup(r.text, "html.parser")
                full_text = soup.get_text(" ", strip=True)
                if _is_fb_unavailable_text(full_text) or any(k in full_text.lower() for k in [
                    "trang này không tồn tại",
                    "rất tiếc, đã xảy ra lỗi",
                    "sorry, something went wrong",
                ]):
                    continue

                paragraphs = [p.get_text(" ", strip=True) for p in soup.find_all("p") if p.get_text(" ", strip=True)]

                embed_post_date = ""
                utime_el = soup.find(attrs={"data-utime": True})
                if utime_el:
                    try:
                        ts_val = int(str(utime_el.get("data-utime") or "").strip())
                        if ts_val > 0:
                            embed_post_date = datetime.fromtimestamp(ts_val, timezone(timedelta(hours=7))).strftime("%d/%m/%Y %H:%M")
                    except Exception:
                        pass
                if not embed_post_date:
                    m_ts = re.search(r'(?:data-utime|publish_time|creation_time)[^\d]{0,10}(\d{9,11})', r.text)
                    if m_ts:
                        try:
                            ts_val = int(m_ts.group(1))
                            if ts_val > 0:
                                embed_post_date = datetime.fromtimestamp(ts_val, timezone(timedelta(hours=7))).strftime("%d/%m/%Y %H:%M")
                        except Exception:
                            pass
                if not embed_post_date and utime_el and utime_el.get_text(strip=True):
                    embed_post_date = utime_el.get_text(strip=True)

                author = ""
                raw_lines = [ln.strip() for ln in soup.get_text("\n", strip=True).split("\n") if ln.strip()]
                if len(raw_lines) >= 2 and raw_lines[0].lower() == "facebook":
                    cand = raw_lines[1]
                    if len(cand) > 2 and not any(tm in cand.lower() for tm in ["trước", "ago", "hôm qua", "hôm nay", "vừa xong"]):
                        author = cand
                if not author:
                    m_author = re.search(r"Facebook\s+([^\n·•]+?)(?:\s+vào|\s+đã|\s+chia sẻ|\s+·|\s+\d+\s+người)", full_text)
                    if m_author:
                        author = m_author.group(1).strip()
                if not author:
                    for a in soup.find_all("a"):
                        t = a.get_text(strip=True)
                        low_t = t.lower()
                        if (
                            t
                            and len(t) > 2
                            and low_t not in ["facebook", "help", "trợ giúp", "xem thêm", "chia sẻ", "go back", "thích", "bình luận"]
                            and not any(tm in low_t for tm in ["trước", "ago", "hôm qua", "hôm nay", "vừa xong", "tháng ", "ngày "])
                            and not re.match(r"^\d", t)
                        ):
                            author = t
                            break

                img_src = ""
                for img in soup.find_all("img"):
                    src = img.get("src", "")
                    if src and ("fbcdn" in src or "fbsbx" in src) and not any(k in src.lower() for k in ["emoji", "static", "rsrc.php"]):
                        img_src = src
                        break

                content = "\n\n".join(paragraphs) if paragraphs else ""
                if not content:
                    clean_lines = [l.strip() for l in soup.get_text("\n", strip=True).split("\n") if len(l.strip()) > 30 and "facebook" not in l.lower()]
                    content = "\n\n".join(clean_lines[:6])

                if (content or embed_post_date) and not _is_fb_unavailable_text(content or full_text):
                    return {
                        "visibility": "Công khai",
                        "account_name": author,
                        "content": content,
                        "image": img_src,
                        "post_date": embed_post_date,
                    }
            except Exception:
                pass
    return None


def fetch_threads_via_embed(target_url: str) -> Optional[Dict[str, Any]]:
    m = re.search(r"threads\.(?:com|net)/@([^/?#]+)/post/([A-Za-z0-9_-]+)", target_url or "")
    if not m:
        return None
    handle, code = m.group(1), m.group(2)
    embed_url = f"https://www.threads.com/@{handle}/post/{code}/embed"
    try:
        r = requests.get(
            embed_url,
            headers={
                "User-Agent": "Mozilla/5.0",
                "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.8",
            },
            timeout=10,
        )
        if r.status_code != 200 or len(r.text) < 500:
            return None
        soup = BeautifulSoup(r.text, "html.parser")
        txt = soup.get_text(" | ", strip=True)
        post_date = ""
        m_dt = re.search(r"(\d{1,2}:\d{2})\s*[·•]\s*(\d{1,2})[-/](\d{1,2})[-/](\d{4})", txt)
        if m_dt:
            raw_dt_str = f"{m_dt.group(2).zfill(2)}/{m_dt.group(3).zfill(2)}/{m_dt.group(4)} {m_dt.group(1)}"
            try:
                try:
                    from zoneinfo import ZoneInfo
                    la_tz = ZoneInfo("America/Los_Angeles")
                except Exception:
                    la_tz = timezone(timedelta(hours=-8))
                vn_tz = timezone(timedelta(hours=7))
                dt_vn = datetime.strptime(raw_dt_str, "%d/%m/%Y %H:%M").replace(tzinfo=la_tz).astimezone(vn_tz)
                post_date = dt_vn.strftime("%d/%m/%Y %H:%M")
            except Exception:
                post_date = raw_dt_str
        else:
            m_d = re.search(r"[·•]\s*(\d{1,2})[-/](\d{1,2})[-/](\d{4})", txt)
            if m_d:
                post_date = f"{m_d.group(1).zfill(2)}/{m_d.group(2).zfill(2)}/{m_d.group(3)}"
        return {"post_date": post_date, "account_id": handle}
    except Exception:
        return None


def check_single_fb_link(
    url: str,
    required_keywords: Optional[List[str]] = None,
    keyword_mode: str = "any",
    require_public: bool = True,
    date_from: str = "",
    date_to: str = "",
) -> Dict[str, Any]:
    """Kiểm tra & thẩm định bất kỳ đường link nào (Facebook, YouTube, TikTok, Báo chí, Cổng thông tin, Web...)."""
    raw_url = (url or "").strip()
    if not raw_url:
        return {
            "url": raw_url,
            "platform": "",
            "canonical_url": "",
            "account_name": "",
            "account_id": "",
            "visibility": "Link trống",
            "post_date": "",
            "content": "",
            "image": "",
            "is_valid": False,
            "status_label": "Không hợp lệ",
            "reason": "Đường dẫn trống",
        }

    if not raw_url.startswith(("http://", "https://")):
        raw_url = "https://" + raw_url

    parsed_u = urllib.parse.urlparse(raw_url)
    if not parsed_u.netloc or "." not in parsed_u.netloc:
        return {
            "url": raw_url,
            "platform": "Không xác định",
            "canonical_url": "",
            "account_name": "",
            "account_id": "",
            "visibility": "Link sai định dạng",
            "post_date": "",
            "content": "",
            "image": "",
            "is_valid": False,
            "status_label": "Không hợp lệ",
            "reason": "Đường dẫn URL không hợp lệ",
        }

    is_fb = is_facebook_url(raw_url)
    platform = detect_platform(raw_url)

    user_agents = (
        [
            "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "WhatsApp/2.21.12.21 A",
            "Twitterbot/1.0",
        ]
        if is_fb
        else [
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
        ]
    )

    res = None
    last_err = ""
    for ua in user_agents:
        try:
            r = requests.get(
                raw_url,
                headers={
                    "User-Agent": ua,
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.8",
                },
                timeout=10,
                allow_redirects=True,
            )
            if r.status_code == 200 and len(r.content) > 200:
                res = r
                break
            last_err = f"HTTP {r.status_code}"
        except Exception as exc:
            last_err = str(exc)

    if res is None and is_fb:
        # Fallback qua Meta embed
        embed_data = fetch_facebook_via_embed(raw_url)
        if not embed_data:
            return {
                "url": raw_url,
                "platform": platform,
                "canonical_url": "",
                "account_name": "",
                "account_id": extract_account_id(raw_url) if is_fb else parsed_u.netloc,
                "visibility": "Link lỗi / Không truy cập được",
                "post_date": "",
                "content": "",
                "image": "",
                "is_valid": False,
                "status_label": "Không hợp lệ",
                "reason": f"Không thể truy cập liên kết ({last_err or 'timeout'})",
            }

    soup = BeautifulSoup(res.content, "html.parser") if res else None

    def _meta(prop_name: str) -> str:
        if not soup:
            return ""
        tag = soup.find("meta", attrs={"property": prop_name}) or soup.find("meta", attrs={"name": prop_name})
        return (tag.get("content") or "").strip() if tag else ""

    og_title = _meta("og:title")
    og_desc = _meta("og:description") or _meta("description")
    og_site = _meta("og:site_name") or _meta("author")
    og_url = _meta("og:url") or (res.url if res else raw_url)
    og_image = _meta("og:image")
    pub_time = _meta("article:published_time") or _meta("og:updated_time") or _meta("date")
    page_title = soup.title.string.strip() if (soup and soup.title and soup.title.string) else ""

    if is_fb:
        account_name = og_title or page_title
        content_text = og_desc
        account_id = extract_account_id(raw_url, og_url)
    elif platform == "Threads":
        raw_title = (og_title or page_title or "").strip()
        # VD: "Kiều Nương (@nuongthichmotminh) trên Threads" hoặc "🌻 (@k62_k69.hthanh) trên Threads"
        m_t = re.match(r"^(.*?)\s*\(@([A-Za-z0-9._-]+)\)\s*(?:trên|on)\s+Threads", raw_title, re.I)
        if m_t:
            account_name = (m_t.group(1) or "").strip() or f"@{m_t.group(2)}"
            account_id = m_t.group(2).strip()
        else:
            m_h = re.search(r"threads\.(?:com|net)/@([A-Za-z0-9._-]+)", og_url or (res.url if res else "") or raw_url)
            account_id = m_h.group(1).strip() if m_h else "threads.com"
            account_name = re.sub(r"\s*(?:trên|on)\s+Threads.*$", "", raw_title, flags=re.I).strip() or f"@{account_id}"
        content_text = (og_desc or page_title or "")[:600]
    else:
        account_name = og_site or parsed_u.netloc.replace("www.", "")
        # Với báo chí / website thường: ghép tiêu đề + mô tả + đoạn đầu bài viết nếu mô tả ngắn
        extra_paras = []
        if len(og_desc) < 120 and soup:
            for p in soup.find_all("p"):
                pt = p.get_text(" ", strip=True)
                if len(pt) > 40:
                    extra_paras.append(pt)
                if len(" ".join(extra_paras)) > 350:
                    break
        title_part = og_title or page_title
        body_part = og_desc or " ".join(extra_paras)
        content_text = f"{title_part}\n{body_part}".strip() if title_part and title_part not in body_part else (body_part or title_part)
        content_text = content_text[:600]
        account_id = platform

    final_url_low = ((res.url if res else "") or "").lower()
    unavailable_msg = is_fb and (_is_fb_unavailable_text(content_text) or _is_fb_unavailable_text(account_name))
    login_blocked = is_fb and (
        "/login" in final_url_low
        or "checkpoint" in final_url_low
        or unavailable_msg
        or (
            account_name.lower() in ("", "facebook", "log in or sign up", "đăng nhập hoặc đăng ký", "log into facebook")
            and not content_text
        )
    )

    # Nếu có cấu hình FB_PROXY_URL trên server đám mây và lần đọc thẳng bị Facebook chặn -> thử lại qua Proxy dân cư
    proxy_url = os.environ.get("FB_PROXY_URL", "").strip()
    if is_fb and login_blocked and proxy_url:
        try:
            pr = requests.get(
                raw_url,
                headers={
                    "User-Agent": "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.8",
                },
                proxies={"http": proxy_url, "https": proxy_url},
                timeout=12,
                allow_redirects=True,
            )
            if pr.status_code == 200 and len(pr.content) > 200 and "/login" not in (pr.url or "").lower():
                psoup = BeautifulSoup(pr.content, "html.parser")
                def _pmeta(pn: str) -> str:
                    tg = psoup.find("meta", attrs={"property": pn}) or psoup.find("meta", attrs={"name": pn})
                    return (tg.get("content") or "").strip() if tg else ""
                p_title = _pmeta("og:title") or (psoup.title.string.strip() if (psoup.title and psoup.title.string) else "")
                p_desc = _pmeta("og:description") or _pmeta("description")
                p_url = _pmeta("og:url") or pr.url
                if p_desc and not _is_fb_unavailable_text(p_desc):
                    account_name = p_title or account_name
                    content_text = p_desc
                    og_url = p_url
                    og_image = _pmeta("og:image") or og_image
                    account_id = extract_account_id(raw_url, og_url)
                    login_blocked = False
                    unavailable_msg = False
        except Exception:
            pass

    # NẾU BỊ ĐIỀU HƯỚNG VỀ /login/?next=...: giải mã URL gốc từ tham số next= để lấy đúng permalink & ID
    decoded_next_url = ""
    for candidate_u in (og_url, res.url if res else ""):
        if candidate_u and "/login" in candidate_u.lower() and "next=" in candidate_u:
            try:
                qs = urllib.parse.parse_qs(urllib.parse.urlparse(candidate_u).query)
                nxt = (qs.get("next") or [""])[0]
                if nxt:
                    decoded_next_url = urllib.parse.unquote(nxt)
                    # Bỏ tham số rdid và share_url để tránh plugins/post.php bị kẹt theo link /share/
                    p_nxt = urllib.parse.urlparse(decoded_next_url)
                    nxt_qs = urllib.parse.parse_qs(p_nxt.query)
                    cleaned_qs = {k: v[0] for k, v in nxt_qs.items() if k not in ("rdid", "share_url")}
                    if cleaned_qs:
                        decoded_next_url = urllib.parse.urlunparse(
                            p_nxt._replace(query=urllib.parse.urlencode(cleaned_qs))
                        )
                    break
            except Exception:
                pass
    if decoded_next_url and is_fb:
        og_url = decoded_next_url
        if not account_id:
            account_id = extract_account_id(raw_url, decoded_next_url)

    # NẾU BỊ ĐIỀU HƯỚNG VỀ LOGIN, THIẾU NỘI DUNG, HOẶC CHƯA CÓ NGÀY ĐĂNG: DÙNG EMBED META FALLBACK
    embed_post_date = ""
    if is_fb:
        embed_target = (
            og_url
            if (og_url and "/share/" not in og_url.lower() and "/login" not in og_url.lower())
            else raw_url
        )
        need_content = bool(login_blocked or not content_text)
        embed_data = fetch_facebook_via_embed(embed_target)
        if embed_data:
            if embed_data.get("post_date"):
                embed_post_date = embed_data["post_date"]
            if need_content:
                has_valid_embed = bool(
                    embed_data.get("content")
                    or embed_data.get("post_date")
                    or (embed_data.get("account_name") and embed_data.get("account_name") != "Không khả dụng")
                )
                if embed_data.get("visibility") == "Công khai" and has_valid_embed and not _is_fb_unavailable_text(embed_data.get("content", "")):
                    login_blocked = False
                    unavailable_msg = False
                    content_text = embed_data.get("content") or "(Chia sẻ bài viết công khai)"
                    if embed_data.get("account_name"):
                        account_name = embed_data["account_name"]
                    if embed_data.get("image") and not og_image:
                        og_image = embed_data["image"]
                elif embed_data.get("visibility") == "Riêng tư / Yêu cầu đăng nhập":
                    login_blocked = True
    elif platform == "Threads":
        t_embed = fetch_threads_via_embed(og_url or (res.url if res else "") or raw_url)
        if t_embed:
            if t_embed.get("post_date"):
                embed_post_date = t_embed["post_date"]
            if t_embed.get("account_id") and (not account_id or account_id == "threads.com"):
                account_id = t_embed["account_id"]

    if login_blocked or unavailable_msg:
        visibility = "Riêng tư / Yêu cầu đăng nhập"
        if unavailable_msg:
            content_text = "(Không đọc được nội dung công khai — link cần đăng nhập hoặc IP máy chủ bị hạn chế)"
            account_name = ""
        else:
            account_name = "" if account_name.lower() in ("facebook", "log into facebook", "log in or sign up") else account_name
    elif content_text or (account_name and account_name.lower() != "facebook"):
        visibility = "Công khai"
    else:
        visibility = "Không đọc được nội dung"

    dates_found = extract_post_dates(pub_time) if pub_time else []
    if not dates_found and pub_time:
        pt_clean = pub_time.strip()
        try:
            iso_val = pt_clean[:-1] + "+00:00" if pt_clean.endswith("Z") else pt_clean
            dt_pub = datetime.fromisoformat(iso_val)
            if dt_pub.tzinfo is None:
                dt_pub = dt_pub.replace(tzinfo=timezone.utc)
            dt_vn = dt_pub.astimezone(timezone(timedelta(hours=7)))
            dates_found = [dt_vn.strftime("%d/%m/%Y %H:%M")]
        except Exception:
            m_iso = re.match(r"^(20\d{2})-(\d{2})-(\d{2})", pt_clean)
            if m_iso:
                dates_found = [f"{m_iso.group(3)}/{m_iso.group(2)}/{m_iso.group(1)}"]
    if not embed_post_date and soup:
        utime_main = soup.find(attrs={"data-utime": True})
        if utime_main:
            try:
                ts_m = int(str(utime_main.get("data-utime") or "").strip())
                if ts_m > 0:
                    embed_post_date = datetime.fromtimestamp(ts_m, timezone(timedelta(hours=7))).strftime("%d/%m/%Y %H:%M")
            except Exception:
                pass
    post_date = embed_post_date or (dates_found[0] if dates_found else "")

    reasons: List[str] = []
    if is_fb:
        target_check_url = (og_url or (res.url if res else "") or raw_url).strip()
        parsed_chk = urllib.parse.urlparse(target_check_url)
        path_low = (parsed_chk.path or "").lower().rstrip("/")
        qs_chk = urllib.parse.parse_qs(parsed_chk.query)
        has_post_token = any(
            seg in path_low
            for seg in ("/posts/", "/permalink.php", "/story.php", "/videos/", "/video.php", "/reel/", "/reels/", "/watch", "/photo", "/photos/", "/share/p/", "/share/v/", "/share/r/", "/permalink/")
        ) or ("story_fbid" in qs_chk) or ("fbid" in qs_chk) or ("v" in qs_chk and "/watch" in path_low)
        segs = [s for s in path_low.split("/") if s]
        is_profile_url = (
            not has_post_token
            and (
                path_low == "/profile.php"
                or len(segs) == 1 and segs[0] not in ("share",)
                or (len(segs) >= 2 and segs[0] == "people")
            )
        )
        low_content_chk = (content_text or "").lower()
        is_profile_blurb = (
            "đang ở trên facebook. tham gia facebook để kết nối" in low_content_chk
            or "is on facebook. join facebook to connect" in low_content_chk
        )
        if is_profile_url or is_profile_blurb:
            reasons.append("Đây là link trang cá nhân, không phải link bài viết")

    if require_public and visibility != "Công khai":
        reasons.append(f"Trạng thái '{visibility}' (chưa mở Công khai)")

    clean_kws = [k.strip().lower() for k in (required_keywords or []) if k.strip()]
    if clean_kws:
        haystack = f"{account_name} {content_text}".lower()
        matched = [k for k in clean_kws if k in haystack]
        if keyword_mode == "all":
            missing = [k for k in clean_kws if k not in haystack]
            if missing:
                reasons.append(f"Thiếu từ khóa bắt buộc: {', '.join(missing)}")
        else:
            if not matched:
                reasons.append(f"Không khớp từ khóa tiêu chí ({', '.join(clean_kws)})")

    if (date_from or date_to) and post_date:
        parsed_post = _parse_vn_date(post_date)
        if parsed_post:
            d_from = _parse_vn_date(date_from) if date_from else None
            d_to = _parse_vn_date(date_to) if date_to else None
            if d_from and parsed_post < d_from:
                reasons.append(f"Ngày {post_date} trước mốc {date_from}")
            if d_to and parsed_post > d_to:
                reasons.append(f"Ngày {post_date} sau mốc {date_to}")

    is_valid = len(reasons) == 0
    return {
        "url": raw_url,
        "platform": platform,
        "canonical_url": og_url,
        "account_name": account_name or "(Không xác định)",
        "account_id": account_id,
        "visibility": visibility,
        "post_date": post_date or "(Không ghi trong đoạn đầu)",
        "content": content_text or "(Không có nội dung hiển thị công khai)",
        "image": og_image,
        "is_valid": is_valid,
        "status_label": "Hợp lệ" if is_valid else "Không hợp lệ",
        "reason": "Đạt đủ tiêu chí kiểm tra" if is_valid else "; ".join(reasons),
    }


check_single_link = check_single_fb_link


def export_results_to_excel(rows: List[Dict[str, Any]], criteria_note: str = "") -> bytes:
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "ThamDinhLink"

    thin = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws.merge_cells("A1:I1")
    ws["A1"] = "BÁO CÁO KIỂM TRA & THẨM ĐỊNH LINK ĐA NỀN TẢNG (KINI LINKGUARD)"
    ws["A1"].font = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
    ws["A1"].fill = PatternFill("solid", fgColor="1E3A8A")
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 30

    if criteria_note:
        ws.merge_cells("A2:I2")
        ws["A2"] = f"Tiêu chí áp dụng: {criteria_note} | Thời gian xuất: {datetime.now().strftime('%d/%m/%Y %H:%M')}"
        ws["A2"].font = Font(name="Calibri", size=10, italic=True, color="334155")
        ws["A2"].alignment = Alignment(horizontal="left", vertical="center")
        ws.row_dimensions[2].height = 20
        header_row = 3
    else:
        header_row = 2

    headers = [
        "STT",
        "Đường dẫn (Link gốc)",
        "Chủ tài khoản / Nguồn trang",
        "Nền tảng / ID",
        "Trạng thái hiển thị",
        "Thời gian ghi nhận",
        "Nội dung bài đăng / Bài viết",
        "Kết luận",
        "Lý do / Ghi chú",
    ]
    header_fill = PatternFill("solid", fgColor="2563EB")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")

    for col_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=header_row, column=col_idx, value=h)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border
    ws.row_dimensions[header_row].height = 26

    green_fill = PatternFill("solid", fgColor="DCFCE7")
    green_font = Font(name="Calibri", size=11, bold=True, color="166534")
    red_fill = PatternFill("solid", fgColor="FEE2E2")
    red_font = Font(name="Calibri", size=11, bold=True, color="991B1B")

    for idx, r in enumerate(rows, start=1):
        row_num = header_row + idx
        plat_id = f"{r.get('platform', '')} ({r.get('account_id', '')})".strip(" ()")
        vals = [
            idx,
            r.get("url", ""),
            r.get("account_name", ""),
            plat_id or r.get("account_id", ""),
            r.get("visibility", ""),
            r.get("post_date", ""),
            r.get("content", ""),
            r.get("status_label", ""),
            r.get("reason", ""),
        ]
        for col_idx, v in enumerate(vals, start=1):
            c = ws.cell(row=row_num, column=col_idx, value=v)
            c.font = Font(name="Calibri", size=10.5)
            c.border = border
            c.alignment = Alignment(
                horizontal="center" if col_idx in (1, 4, 5, 6, 8) else "left",
                vertical="top",
                wrap_text=True,
            )
            if col_idx == 8:
                if r.get("is_valid"):
                    c.fill = green_fill
                    c.font = green_font
                else:
                    c.fill = red_fill
                    c.font = red_font

    widths = [6, 38, 24, 20, 22, 18, 52, 16, 34]
    for col_idx, w in enumerate(widths, start=1):
        col_letter = openpyxl.utils.get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = w

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
