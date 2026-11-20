from playwright.sync_api import sync_playwright
from accounts import get_account
from net_utils import goto_with_retry
import sys
import random


# ============================================================
# CONFIG
# ============================================================

# Link TikTok mục tiêu.
# Có thể là profile:
# TARGET_TIKTOK_URL = "https://www.tiktok.com/@username"
#
# Hoặc link video cụ thể:
# TARGET_TIKTOK_URL = "https://www.tiktok.com/@username/video/1234567890"
TARGET_TIKTOK_URL = "https://www.tiktok.com/@danggiaanh18"

# Tự động đóng trình duyệt sau khi chạy xong.
# Đặt False nếu muốn giữ cửa sổ mở để kiểm tra thủ công.
AUTO_CLOSE = True

# Giữ nguyên phần lướt + like cũ, phần này chỉ bật/tắt flow bổ sung phía sau.
ENABLE_TIKTOK_TARGET_FLOW = True

# Các chức năng bổ sung.
ENABLE_TIKTOK_FOLLOW = True
ENABLE_TIKTOK_COMMENT = True

# Số video sẽ xử lý sau khi vào trang chỉ định.
TIKTOK_TARGET_VIDEO_COUNT = 8

# Danh sách bình luận mẫu.
TIKTOK_COMMENTS = [
    "Video hay quá.",
    "Nội dung thú vị.",
    "Cảm ơn bạn đã chia sẻ.",
    "Mình đã xem video này.",
]


# ============================================================
# LOGIN / SESSION
# ============================================================

def is_logged_in(context):
    return any(
        c["name"] == "sessionid" and c["value"]
        for c in context.cookies("https://tiktok.com")
    )


def wait_for_login(context, page, timeout_s=300):
    for _ in range(timeout_s // 2):
        if page.is_closed():
            return False

        try:
            if is_logged_in(context):
                return True

            page.wait_for_timeout(2000)

        except Exception:
            return False

    return False


def close_after_scroll(context, page, session_file, tag):
    # Lưu lại session mới nhất rồi đóng trình duyệt.
    # Trả về False nếu cửa sổ đã bị đóng tay.
    if page.is_closed():
        return False

    try:
        context.storage_state(path=session_file)
        print(tag, "Da luot xong, cap nhat session va tu dong dong trinh duyet.")
        context.close()
        return True

    except Exception as e:
        print(tag, f"Khong dong duoc trinh duyet tu dong: {e}")
        return False


def keep_open_until_closed(context, tag):
    print(tag, "Trinh duyet dang mo. Ban tu dong cua so khi muon ket thuc...")

    try:
        while any(not pg.is_closed() for pg in context.pages):
            context.pages[0].wait_for_timeout(1000)

    except Exception:
        pass


# =========================================================================
# KHU VỰC CŨ: HÀM TỰ ĐỘNG LƯỚT TIKTOK + LIKE
# Giữ nguyên logic phần này theo code hiện tại của bạn.
# =========================================================================

def auto_scroll_tiktok_videos(page, total_videos=15):
    print("[Hệ thống] Bắt đầu chu trình kiểm thử tự động xem video TikTok...")

    # Selector tổng của khối video để kiểm tra trạng thái nạp trang
    video_selector = '[data-e2e="recommend-list-item-container"]'

    try:
        page.wait_for_selector(video_selector, timeout=10000)
    except Exception:
        print("[ Cảnh báo ] Giao diện video tải hơi chậm, bắt đầu chạy cưỡng bức...")

    for i in range(total_videos):
        if page.is_closed():
            break

        print(f"\n--- Đang kiểm thử video thứ {i + 1}/{total_videos} ---")

        # 1. Giả lập hành vi xem video trong khoảng thời gian ngẫu nhiên
        watch_time = random.randint(6000, 12000)
        print(f"[*] Đang giữ màn hình để nạp dữ liệu video và kiểm tra UI trong: {watch_time / 1000} giây...")
        page.wait_for_timeout(watch_time)

        # 2. Xử lý tương tác Like ngẫu nhiên (Tỷ lệ 25% - trung bình lướt 4 bài Like 1 bài)
        if random.random() < 0.25:
            try:
                # Quét trực tiếp nút Like hiển thị tích cực trên màn hình dựa theo thuộc tính data-e2e của TikTok
                # Sử dụng bộ lọc lấy nút đầu tiên đang hiển thị thực tế (.filter(visible=True).first)
                like_icon = page.locator('[data-e2e="like-icon"]').filter(has_text="").filter(visible=True).first

                if like_icon.is_visible():
                    # Kiểm tra xem nút này đã được bấm hay chưa bằng cách kiểm tra màu sắc (đỏ) của thẻ SVG bên trong
                    svg_element = like_icon.locator('svg').first
                    is_already_liked = False

                    if svg_element.is_visible():
                        svg_class = svg_element.get_attribute("class") or ""
                        # Khi đã ấn thích, thuộc tính class hoặc fill của SVG thường chuyển trạng thái màu sắc đặc trưng
                        if "active" in svg_class.lower() or "color" in svg_class.lower():
                            is_already_liked = True

                    if not is_already_liked:
                        print("[Tương tác] Trúng xác suất ngẫu nhiên. Tiến hành bấm Like video...")
                        page.wait_for_timeout(random.randint(1000, 2000))  # Nghỉ ngắn giả lập phản xạ tay

                        # Click force=True đâm xuyên qua màng bảo vệ video player
                        like_icon.click(force=True)
                        print("[Thành công] Đã tự động bấm Thích video TikTok thành công!")

                        page.wait_for_timeout(random.randint(1500, 2500))
                    else:
                        print("[Bỏ qua] Video này hệ thống ghi nhận bạn đã Thích từ trước.")
                else:
                    print("[Cảnh báo] Không tìm thấy nút Thích hiển thị trên khung giao diện hiện tại.")

            except Exception as e:
                print(f"[Lỗi xử lý] Không thể thao tác nút Like: {str(e)}")

        # 3. Thực hiện hành vi chuyển video bằng cách nhấn phím ArrowDown giống người dùng thật
        print("[*] Nhấn phím Mũi tên xuống để chuyển video tiếp theo...")
        page.keyboard.press("ArrowDown")

        # Đợi ổn định hiệu ứng chuyển cảnh mượt mà của TikTok
        page.wait_for_timeout(random.randint(2500, 4000))

        # 4. Kiểm tra nạp DOM để tránh flaky
        try:
            current_loaded_cards = page.locator(video_selector).count()
            js_condition = f"document.querySelectorAll('{video_selector}').length >= {current_loaded_cards}"
            page.wait_for_function(js_condition, timeout=4000)
            print(f"[ Thừa nhận ] Chuyển vùng video thành công. Tổng số block video đã cache: {current_loaded_cards}")

        except Exception:
            pass

    print("[Hệ thống] Kết thúc chu trình tự động lướt video TikTok.")


# =========================================================================
# PHẦN BỔ SUNG: VÀO TRANG CHỈ ĐỊNH + FOLLOW + COMMENT
# Không đụng vào auto_scroll_tiktok_videos().
# =========================================================================

def close_tiktok_popups(page, tag):
    """
    Đóng một số popup phổ biến của TikTok nếu xuất hiện.
    """
    selectors = [
        'button[aria-label="Close"]',
        'button[aria-label="close"]',
        'button[data-e2e="modal-close-inner-button"]',
        'div[role="button"][aria-label="Close"]',
        'button:has-text("Not now")',
        'button:has-text("Không phải bây giờ")',
        'div[role="button"]:has-text("Not now")',
        'div[role="button"]:has-text("Không phải bây giờ")',
    ]

    for selector in selectors:
        try:
            btn = page.locator(selector).first

            if btn.is_visible(timeout=1000):
                btn.click(timeout=2000)
                print(f"{tag} [TikTok] Đã đóng popup: {selector}")
                page.wait_for_timeout(1000)
                return True

        except Exception:
            continue

    return False


def go_to_tiktok_target(page, target_url, tag):
    """
    Đi tới profile/video TikTok chỉ định.
    """
    print(f"{tag} [TikTok] Đang mở trang mục tiêu: {target_url}")

    try:
        goto_with_retry(page, target_url, tag)
        page.wait_for_timeout(6000)

        close_tiktok_popups(page, tag)

        print(f"{tag} [TikTok] URL hiện tại sau redirect: {page.url}")
        return True

    except Exception as e:
        print(f"{tag} [TikTok] Lỗi khi mở trang mục tiêu: {e}")
        return False


def is_tiktok_video_url(url):
    """
    Kiểm tra link hiện tại có phải link video TikTok hay không.
    """
    return "/video/" in str(url)


def open_first_video_on_profile(page, tag):
    """
    Nếu TARGET_TIKTOK_URL là profile, hàm này sẽ mở video đầu tiên.
    Nếu TARGET_TIKTOK_URL đã là video thì không cần dùng.
    """
    print(f"{tag} [TikTok] Đang thử mở video đầu tiên trên profile...")

    selectors = [
        '[data-e2e="user-post-item"]',
        'div[data-e2e="user-post-item"]',
        'a[href*="/video/"]',
    ]

    for selector in selectors:
        try:
            item = page.locator(selector).first

            if item.is_visible(timeout=4000):
                item.click(timeout=5000)
                print(f"{tag} [TikTok] Đã mở video đầu tiên trên profile.")
                page.wait_for_timeout(5000)
                return True

        except Exception:
            continue

    print(f"{tag} [TikTok] Không mở được video đầu tiên trên profile.")
    return False


def follow_tiktok_target(page, tag):
    """
    Bấm Follow trên profile/video nếu có nút Follow.
    """
    print(f"{tag} [TikTok] Đang kiểm tra nút Follow...")

    selectors = [
        '[data-e2e="follow-button"]',
        'button:has-text("Follow")',
        'button:has-text("Theo dõi")',
        'button:has-text("追蹤")',
        'button:has-text("关注")',
    ]

    for selector in selectors:
        try:
            btn = page.locator(selector).first

            if not btn.is_visible(timeout=1500):
                continue

            text = ""

            try:
                text = btn.inner_text(timeout=1000).strip()
            except Exception:
                pass

            lowered = text.lower()

            if (
                "following" in lowered
                or "friends" in lowered
                or "đang theo dõi" in lowered
                or "bạn bè" in lowered
                or "追蹤中" in text
                or "已关注" in text
            ):
                print(f"{tag} [TikTok] Đã follow từ trước hoặc đang là bạn bè.")
                return 0

            page.wait_for_timeout(random.randint(1200, 2400))
            btn.click(timeout=3000)

            print(f"{tag} [TikTok] Đã bấm Follow.")
            page.wait_for_timeout(random.randint(2000, 3500))
            return 1

        except Exception:
            continue

    print(f"{tag} [TikTok] Không tìm thấy nút Follow phù hợp.")
    return 0


def open_tiktok_comment_panel(page, tag):
    """
    Mở khung comment của video hiện tại.
    """
    selectors = [
        '[data-e2e="comment-icon"]',
        'span[data-e2e="comment-icon"]',
        'button[aria-label*="comment"]',
        'button[aria-label*="Comment"]',
        'button[aria-label*="bình luận"]',
        'button[aria-label*="Bình luận"]',
    ]

    for selector in selectors:
        try:
            btn = page.locator(selector).filter(visible=True).first

            if btn.is_visible(timeout=1500):
                btn.click(force=True, timeout=3000)
                print(f"{tag} [TikTok] Đã mở khung bình luận.")
                page.wait_for_timeout(random.randint(2000, 3500))
                return True

        except Exception:
            continue

    print(f"{tag} [TikTok] Không tìm thấy nút mở bình luận.")
    return False


def comment_current_tiktok_video(page, tag):
    """
    Bình luận vào video hiện tại.
    """
    try:
        if not open_tiktok_comment_panel(page, tag):
            return 0

        text = random.choice(TIKTOK_COMMENTS)

        textbox_selectors = [
            '[data-e2e="comment-input"]',
            'div[contenteditable="true"]',
            'div[role="textbox"]',
            'textarea',
        ]

        target_box = None

        for selector in textbox_selectors:
            try:
                box = page.locator(selector).filter(visible=True).first

                if box.is_visible(timeout=2000):
                    target_box = box
                    break

            except Exception:
                continue

        if not target_box:
            print(f"{tag} [TikTok] Không tìm thấy ô nhập bình luận.")
            return 0

        target_box.click(timeout=3000)
        page.wait_for_timeout(random.randint(700, 1300))

        page.keyboard.type(text, delay=random.randint(60, 130))
        page.wait_for_timeout(random.randint(1000, 1800))

        post_selectors = [
            '[data-e2e="comment-post"]',
            'button:has-text("Post")',
            'button:has-text("Đăng")',
            'button:has-text("Send")',
            'button:has-text("Gửi")',
        ]

        for selector in post_selectors:
            try:
                post_btn = page.locator(selector).filter(visible=True).first

                if post_btn.is_visible(timeout=1000):
                    post_btn.click(timeout=3000)
                    print(f"{tag} [TikTok] Đã gửi bình luận: {text!r}")
                    page.wait_for_timeout(random.randint(2500, 4000))
                    return 1

            except Exception:
                continue

        page.keyboard.press("Enter")
        print(f"{tag} [TikTok] Đã thử gửi bình luận bằng Enter: {text!r}")
        page.wait_for_timeout(random.randint(2500, 4000))
        return 1

    except Exception as e:
        print(f"{tag} [TikTok] Lỗi khi bình luận: {e}")
        return 0


def interact_tiktok_target(page, target_url, tag, account_name="unknown"):
    """
    Flow phụ sau khi auto_scroll_tiktok_videos() chạy xong:
    - Vào link TikTok chỉ định
    - Follow nếu có
    - Nếu là profile thì mở video đầu tiên
    - Bình luận một số video
    - Chuyển video bằng ArrowDown
    """
    print(f"{tag} [TikTok] Bắt đầu flow bổ sung cho trang mục tiêu.")

    if not go_to_tiktok_target(page, target_url, tag):
        return

    followed_count = 0
    commented_count = 0

    if ENABLE_TIKTOK_FOLLOW:
        followed_count += follow_tiktok_target(page, tag)

    if not is_tiktok_video_url(page.url):
        open_first_video_on_profile(page, tag)

    page.wait_for_timeout(3000)

    for step in range(TIKTOK_TARGET_VIDEO_COUNT):
        if page.is_closed():
            break

        print(f"{tag} [TikTok] Đang xử lý video mục tiêu {step + 1}/{TIKTOK_TARGET_VIDEO_COUNT}")

        watch_time = random.randint(5000, 10000)
        print(f"{tag} [TikTok] Xem video trong {watch_time / 1000:.1f}s")
        page.wait_for_timeout(watch_time)

        if ENABLE_TIKTOK_COMMENT and step % 3 == 0:
            commented_count += comment_current_tiktok_video(page, tag)

            try:
                page.keyboard.press("Escape")
                page.wait_for_timeout(1200)
            except Exception:
                pass

        try:
            print(f"{tag} [TikTok] Chuyển sang video tiếp theo.")
            page.keyboard.press("ArrowDown")
            page.wait_for_timeout(random.randint(2500, 4500))

        except Exception as e:
            print(f"{tag} [TikTok] Không chuyển được video tiếp theo: {e}")
            break

    print(
        f"{tag} [TikTok] Tổng kết flow bổ sung: "
        f"Follow={followed_count}, "
        f"Comment={commented_count}"
    )


# ============================================================
# LOGIN TIKTOK MAIN
# ============================================================

def login_tiktok(acc):
    tag = f"[tiktok/{acc['name']}]"
    session_file = acc["session_file"]
    fail_png = f"tiktok_fail_{acc['name']}.png"

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            acc["profile_dir"],
            headless=False,
            channel="chrome"
        )

        page = context.pages[0] if context.pages else context.new_page()

        # Nạp cookie từ account config nếu có.
        if not is_logged_in(context) and acc.get("cookies"):
            context.add_cookies(acc["cookies"])
            print(tag, f"Da nap {len(acc['cookies'])} cookie tu .env")

        goto_with_retry(page, "https://www.tiktok.com/", tag)
        page.wait_for_timeout(3000)

        if not is_logged_in(context):
            if acc.get("email") and acc.get("password"):
                goto_with_retry(page, "https://www.tiktok.com/login/phone-or-email/email", tag)

                try:
                    page.wait_for_selector('input[name="username"]', timeout=15000)
                    page.type('input[name="username"]', acc["email"], delay=80)
                    page.type('input[type="password"]', acc["password"], delay=80)
                    page.click('button[type="submit"]')
                    page.wait_for_timeout(5000)

                except Exception as e:
                    print(tag, f"Loi khi dien thong tin dang nhap TikTok: {e}")

            else:
                print(tag, "Chua co email/mat khau trong .env, hay dang nhap tay.")
                goto_with_retry(page, "https://www.tiktok.com/login", tag)

        if not is_logged_in(context):
            print(
                tag,
                "Chua dang nhap duoc. Hay xu ly captcha/xac minh hoac dang nhap tay "
                "trong trinh duyet (KHONG dong cua so). Script tu nhan dien khi xong..."
            )

            if not wait_for_login(context, page):
                if page.is_closed():
                    print(tag, "Cua so trinh duyet da bi dong truoc khi dang nhap xong.")

                else:
                    print(tag, "Het 5 phut ma van chua dang nhap duoc. URL:", page.url)
                    page.screenshot(path=fail_png)
                    print(tag, "Da luu anh man hinh vao", fail_png)
                    keep_open_until_closed(context, tag)

                return

        if is_logged_in(context):
            context.storage_state(path=session_file)
            print(tag, "✅ Đăng nhập TikTok thành công, đã lưu session vào", session_file)

            page.wait_for_timeout(3000)

            # ============================================================
            # PHẦN CŨ: GIỮ NGUYÊN LƯỚT + LIKE
            # ============================================================
            auto_scroll_tiktok_videos(page, total_videos=20)

            # ============================================================
            # PHẦN MỚI: CHỈ BỔ SUNG SAU KHI LƯỚT XONG
            # ============================================================
            if ENABLE_TIKTOK_TARGET_FLOW:
                interact_tiktok_target(
                    page,
                    TARGET_TIKTOK_URL,
                    tag,
                    account_name=acc["name"]
                )

            if AUTO_CLOSE and close_after_scroll(context, page, session_file, tag):
                return

        else:
            print(tag, "❌ Đăng nhập TikTok THẤT BẠI")
            print(tag, "URL h hiện tại:", page.url)
            page.screenshot(path=fail_png)
            print(tag, "Da luu anh man hinh vao", fail_png)

        keep_open_until_closed(context, tag)


# ============================================================
# ENTRYPOINT
# ============================================================

if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "acc1"
    login_tiktok(get_account("tiktok", name))
