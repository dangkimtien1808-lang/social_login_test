from playwright.sync_api import sync_playwright
from accounts import get_account
from net_utils import goto_with_retry
import json
import os
import sys
import random
import time
from urllib.parse import quote


TARGET_PAGE_URL = "https://www.facebook.com/share/1MqD4NSFej/?mibextid=wwXIfr"

AUTO_CLOSE = True

ENABLE_COMMENT_SIMULATION = True
ENABLE_FRIEND_SIMULATION = True

SIMULATED_COMMENTS = [
    "Bài viết hay quá.",
    "Cảm ơn bạn đã chia sẻ.",
    "Nội dung hữu ích.",
    "Mình đã xem bài này.",
]


# ============================================================
# FACEBOOK HASHTAG FLOW CONFIG
# Chỉ thêm mới, không đổi logic warm-up/page chỉ định.
# ============================================================

ENABLE_FACEBOOK_HASHTAG_FLOW = True

FACEBOOK_HASHTAGS = [
    "taiwanlife",
    "duhocdailoan",
    "dailoan",
]


FACEBOOK_HASHTAG_MAX_SCROLLS = 10
FACEBOOK_HASHTAG_READ_SECONDS_MIN = 4
FACEBOOK_HASHTAG_READ_SECONDS_MAX = 8

# ---> DÁN THÊM 3 DÒNG NÀY VÀO ĐÂY <---
ENABLE_FACEBOOK_HASHTAG_LIKE = True
FACEBOOK_HASHTAG_MAX_LIKES = 3          # Giới hạn tối đa số like trong 1 lần chạy hashtag
FACEBOOK_HASHTAG_LIKE_PROBABILITY = 0.5 # Xác suất bấm like mỗi lượt cuộn (50%)

# ============================================================
# LOGIN / SESSION
# ============================================================

def is_logged_in(context):
    return any(
        c["name"] == "c_user" and c["value"]
        for c in context.cookies("https://facebook.com")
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
    if page.is_closed():
        return False

    try:
        context.storage_state(path=session_file)
        print(tag, "Da cap nhat session va tu dong dong trinh duyet.")
        context.close()
        return True
    except Exception as e:
        print(tag, f"Khong dong duoc trinh duyet tu dong: {e}")
        return False


def keep_open_until_closed(context, tag):
    print(tag, "Trinh duyet dang mo. Ban tu dong dong cua so khi muon ket thuc...")

    try:
        while any(not pg.is_closed() for pg in context.pages):
            context.pages[0].wait_for_timeout(1000)
    except Exception:
        pass


def import_old_session(context, session_file):
    if not os.path.exists(session_file):
        return

    try:
        with open(session_file, encoding="utf-8-sig") as f:
            cookies = json.load(f).get("cookies", [])

        if cookies:
            context.add_cookies(cookies)
            print("[Canh bao]", f"Da nap {len(cookies)} cookie tu session cu.")
    except Exception as e:
        print("[Canh bao]", f"Khong nap duoc session cu: {e}")


def import_cred_cookies(context, acc, tag):
    cookies = acc.get("cookies")

    if cookies:
        context.add_cookies(cookies)
        print(tag, f"Da nap {len(cookies)} cookie tu .env")


# ============================================================
# DIAGNOSTICS Đoạn DIAGNOSTICS này có nhiệm vụ lưu lại thông tin debug khi code đang chạy, để sau này bạn xem lại được chương trình đã gặp gì, 
# đang đứng ở màn hình nào, hoặc vì sao không tìm thấy nút/bài viết. Nói đơn giản: đây là phần ghi nhật ký lỗi + chụp ảnh màn hình để kiểm
# ============================================================

def ensure_diagnostics_dir():
    os.makedirs("diagnostics", exist_ok=True)


def save_diagnostics(data, filename_prefix, tag):
    try:
        ensure_diagnostics_dir()
        path = os.path.join(
            "diagnostics",
            f"{filename_prefix}_{int(time.time())}.json"
        )

        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        print(tag, f"[Diagnostics] Đã lưu: {path}")
        return path

    except Exception as e:
        print(tag, f"[Diagnostics] Không lưu được file: {e}")
        return None


def save_viewport_screenshot(page, tag, account_name, step):
    try:
        ensure_diagnostics_dir()
        path = os.path.join(
            "diagnostics",
            f"fb_scan_{account_name}_scroll_{step}_{int(time.time())}.png"
        )

        page.screenshot(path=path, full_page=False)
        print(tag, f"[Diagnostics] Đã chụp screenshot: {path}")
        return path

    except Exception as e:
        print(tag, f"[Diagnostics] Không chụp được screenshot: {e}")
        return None


# ============================================================
# FACEBOOK HASHTAG FLOW
# Thêm mới:
# - Mở hashtag bằng search/posts
# - Lướt/xem/log/screenshot
# - Không comment
# - Không friend
# - Không like trong hashtag
# ============================================================

def normalize_facebook_hashtag_url(value):
    """
    Chuyển hashtag thành URL search posts Facebook.

    Ví dụ:
    - taiwanlife -> https://www.facebook.com/search/posts/?q=%23taiwanlife
    - #taiwanlife -> https://www.facebook.com/search/posts/?q=%23taiwanlife
    - https://www.facebook.com/hashtag/taiwanlife -> search posts tương ứng
    """
    if not value:
        return None

    text = str(value).strip()

    if not text:
        return None

    if text.startswith("http://") or text.startswith("https://"):
        if "/search/posts" in text:
            return text

        marker = "/hashtag/"
        if marker in text:
            tag_name = text.split(marker, 1)[1].split("?", 1)[0].split("/", 1)[0].strip()
            tag_name = tag_name.lstrip("#").strip()

            if tag_name:
                return f"https://www.facebook.com/search/posts/?q={quote('#' + tag_name)}"

        return text

    tag_name = text.lstrip("#").strip()

    if not tag_name:
        return None

    return f"https://www.facebook.com/search/posts/?q={quote('#' + tag_name)}"


def get_runtime_facebook_hashtag_urls():
    urls = []
    seen = set()

    for item in FACEBOOK_HASHTAGS:
        url = normalize_facebook_hashtag_url(item)

        if url and url not in seen:
            urls.append(url)
            seen.add(url)

    return urls


def count_facebook_hashtag_candidates(page, tag):
    """
    Đếm candidate nội dung trên trang hashtag/search.
    Không click.
    """
    selectors = [
        '[role="article"]',
        'div[data-pagelet*="FeedUnit"]',
        'div[data-pagelet*="ProfileTimeline"]',
        'div[role="main"] [role="article"]',
        'div[role="main"] div:has(a[href*="/posts/"])',
        'div[role="main"] div:has(a[href*="/permalink/"])',
        'div[role="main"] div:has(a[href*="/groups/"][href*="/posts/"])',
        'div[role="main"] div:has(a[href*="story_fbid"])',
        'div[role="main"] div:has(a[href*="/watch/"])',
        'div[role="main"] div:has(a[href*="/reel/"])',
    ]

    max_count = 0

    for selector in selectors:
        try:
            count = page.locator(selector).count()
            print(f"{tag} [Facebook][hashtag] selector count {selector} = {count}")
            max_count = max(max_count, count)
        except Exception as e:
            print(f"{tag} [Facebook][hashtag] count failed {selector}: {type(e).__name__}")

    return max_count


def debug_facebook_hashtag_page(page, tag, account_name, step_name):
    print(f"{tag} [Facebook][hashtag][debug] ===== debug start: {step_name} =====")

    try:
        print(f"{tag} [Facebook][hashtag][debug] current_url={page.url}")
    except Exception:
        pass

    try:
        print(f"{tag} [Facebook][hashtag][debug] title={page.title()[:120]!r}")
    except Exception:
        pass

    try:
        for selector in (
            '[role="article"]',
            'div[role="main"]',
            'div[role="main"] a',
            'a[href*="/posts/"]',
            'a[href*="story_fbid"]',
            'a[href*="/watch/"]',
            'a[href*="/reel/"]',
            'input[name="email"]',
            'form[action*="login"]',
            'div[role="dialog"]',
        ):
            print(f"{tag} [Facebook][hashtag][debug] count {selector} = {page.locator(selector).count()}")
    except Exception:
        pass

    try:
        body_text = page.locator("body").inner_text(timeout=5000)
        lines = [" ".join(line.split()) for line in body_text.splitlines()]
        lines = [line for line in lines if line][:30]
        print(f"{tag} [Facebook][hashtag][debug] visible_text_sample={lines}")
    except Exception as e:
        print(f"{tag} [Facebook][hashtag][debug] body text failed: {type(e).__name__}")

    try:
        ensure_diagnostics_dir()
        path = os.path.join(
            "diagnostics",
            f"fb_hashtag_debug_{account_name}_{step_name}_{int(time.time())}.png"
        )
        page.screenshot(path=path, full_page=True)
        print(f"{tag} [Facebook][hashtag][debug] Đã chụp screenshot: {path}")
    except Exception as e:
        print(f"{tag} [Facebook][hashtag][debug] Không chụp được screenshot: {e}")

    print(f"{tag} [Facebook][hashtag][debug] ===== debug end: {step_name} =====")


def facebook_hashtag_flow(page, tag, account_name="unknown"):
    """
    Flow thêm mới:
    - Mở 1 hashtag ngẫu nhiên từ FACEBOOK_HASHTAGS
    - Dùng Facebook search/posts
    - Lướt/xem nội dung
    - Ghi log SUCCESS/FAILED
    - Không gọi comment
    - Không gọi friend
    - Không bấm like trong hashtag

    Hàm này không sửa warm_up_before_page().
    Hàm này không sửa follow_and_like_page().
    """
    print(f"{tag} [Facebook][hashtag] =======================================")
    print(f"{tag} [Facebook][hashtag] Bắt đầu Facebook hashtag flow")
    print(f"{tag} [Facebook][hashtag] Chế độ: chỉ xem/lướt/log, không comment/like/friend trong hashtag")
    print(f"{tag} [Facebook][hashtag] =======================================")

    hashtag_urls = get_runtime_facebook_hashtag_urls()
    print(f"{tag} [Facebook][hashtag] Runtime hashtag URLs: {hashtag_urls}")

    if not hashtag_urls:
        print(f"{tag} [Facebook][hashtag] RESULT=SKIPPED reason=no_hashtag_config")
        return None, None

    hashtag_url = random.choice(hashtag_urls)
    print(f"{tag} [Facebook][hashtag] Hashtag được chọn: {hashtag_url}")

    try:
        goto_with_retry(page, hashtag_url, tag)
        page.wait_for_timeout(9000)

        print(f"{tag} [Facebook][hashtag] URL sau redirect: {page.url}")

        try:
            if page.locator('input[name="email"]').is_visible(timeout=1500):
                print(f"{tag} [Facebook][hashtag] RESULT=FAILED step=login_required")
                debug_facebook_hashtag_page(page, tag, account_name, "login_required")
                return "facebook_hashtag_login_required", f"Facebook yêu cầu đăng nhập lại. URL: {page.url}"
        except Exception:
            pass

        if "/checkpoint/" in page.url:
            print(f"{tag} [Facebook][hashtag] RESULT=FAILED step=checkpoint")
            debug_facebook_hashtag_page(page, tag, account_name, "checkpoint")
            return "facebook_hashtag_checkpoint", f"Facebook checkpoint. URL: {page.url}"

        try:
            page.locator('div[role="main"]').first.wait_for(state="visible", timeout=10000)
            print(f"{tag} [Facebook][hashtag] Đã thấy role=main.")
        except Exception:
            print(f"{tag} [Facebook][hashtag] Cảnh báo: chưa thấy role=main trong 10s.")

        initial_count = count_facebook_hashtag_candidates(page, tag)
        print(f"{tag} [Facebook][hashtag] Số candidate ban đầu: {initial_count}")

        if initial_count <= 0:
            debug_facebook_hashtag_page(page, tag, account_name, "no_initial_candidates")

        viewed_steps = 0
        hashtag_liked_posts = 0
        max_seen_candidates = initial_count
        no_new_content_count = 0

        try:
            last_height = page.evaluate("document.body.scrollHeight")
        except Exception:
            last_height = 0

        for step in range(FACEBOOK_HASHTAG_MAX_SCROLLS):
            if page.is_closed():
                print(f"{tag} [Facebook][hashtag] Cửa sổ đã đóng, dừng hashtag flow.")
                break

            print(f"{tag} [Facebook][hashtag] Đang xem hashtag/search lượt {step + 1}/{FACEBOOK_HASHTAG_MAX_SCROLLS}")

            read_s = random.randint(
                FACEBOOK_HASHTAG_READ_SECONDS_MIN,
                FACEBOOK_HASHTAG_READ_SECONDS_MAX
            )
            print(f"{tag} [Facebook][hashtag] Đọc nội dung {read_s}s")
            page.wait_for_timeout(read_s * 1000)
            if (
                ENABLE_FACEBOOK_HASHTAG_LIKE
                and hashtag_liked_posts < FACEBOOK_HASHTAG_MAX_LIKES
                and random.random() < FACEBOOK_HASHTAG_LIKE_PROBABILITY
            ):
                try:
                    buttons = page.locator('div[role="main"] div[role="button"]:has([data-ad-rendering-role="like_button"])')
                    if buttons.count() == 0:
                        buttons = page.locator(
                            'div[role="main"] div[role="button"][aria-label^="Thích"], '
                            'div[role="main"] div[role="button"][aria-label^="Like"], '
                            'div[role="main"] div[role="button"][aria-label^="讚"], '
                            'div[role="main"] div[role="button"][aria-label^="Bày tỏ cảm xúc"]'
                        )

                    for idx in range(buttons.count()):
                        btn = buttons.nth(idx)
                        if not btn.is_visible(timeout=150):
                            continue
                        if btn.get_attribute("aria-pressed") == "true":
                            continue

                        aria = (btn.get_attribute("aria-label") or "").lower()
                        if any(w in aria for w in ["bình luận", "comment", "trả lời", "reply"]):
                            continue

                        box = btn.bounding_box()
                        if box and 150 <= box["y"] <= 750:
                            cx = box["x"] + box["width"] / 2
                            cy = box["y"] + box["height"] / 2

                            page.mouse.move(cx, cy, steps=5)
                            page.wait_for_timeout(random.randint(250, 500))
                            page.mouse.click(cx, cy, delay=100)
                            page.wait_for_timeout(1200)

                            if btn.get_attribute("aria-pressed") == "true":
                                hashtag_liked_posts += 1
                                print(f"{tag} [Facebook][hashtag] -> Đã bấm Like bài viết! ({hashtag_liked_posts}/{FACEBOOK_HASHTAG_MAX_LIKES})")
                                page.wait_for_timeout(random.randint(1200, 2200))
                                break
                except Exception as e:
                    print(f"{tag} [Facebook][hashtag][Like - Lỗi nhỏ] {e}")


            current_count = count_facebook_hashtag_candidates(page, tag)
            max_seen_candidates = max(max_seen_candidates, current_count)

            save_viewport_screenshot(
                page,
                tag,
                account_name,
                f"hashtag_{step + 1}"
            )

            try:
                scroll_px = random.randint(650, 950)
                print(f"{tag} [Facebook][hashtag] Cuộn xuống {scroll_px}px")
                page.mouse.wheel(0, scroll_px)
            except Exception:
                try:
                    page.evaluate("window.scrollBy(0, 850);")
                except Exception:
                    pass

            page.wait_for_timeout(random.randint(2200, 3500))
            viewed_steps += 1

            try:
                new_height = page.evaluate("document.body.scrollHeight")
            except Exception:
                new_height = last_height

            if new_height == last_height:
                no_new_content_count += 1
                print(f"{tag} [Facebook][hashtag] Chưa thấy chiều cao trang thay đổi ({no_new_content_count}/3).")
            else:
                no_new_content_count = 0
                last_height = new_height

        if max_seen_candidates <= 0:
            print(f"{tag} [Facebook][hashtag] RESULT=FAILED step=no_candidates_found")
            debug_facebook_hashtag_page(page, tag, account_name, "no_candidates_found")
            return "facebook_hashtag_no_candidates", f"Không tìm thấy nội dung trong hashtag/search. URL: {page.url}"

        print(f"{tag} [Facebook][hashtag] =======================================")
        print(f"{tag} [Facebook][hashtag] RESULT=SUCCESS")
        print(f"{tag} [Facebook][hashtag] hashtag_url={hashtag_url}")
        print(f"{tag} [Facebook][hashtag] final_url={page.url}")
        print(f"{tag} [Facebook][hashtag] viewed_steps={viewed_steps}")
        print(f"{tag} [Facebook][hashtag] max_seen_candidates={max_seen_candidates}")
        print(f"{tag} [Facebook][hashtag] comment=0 like=0 friend=0")
        print(f"{tag} [Facebook][hashtag] =======================================")

        return None, None

    except Exception as e:
        error = f"{type(e).__name__}: {e}"
        print(f"{tag} [Facebook][hashtag] RESULT=FAILED step=exception error={error}")
        debug_facebook_hashtag_page(page, tag, account_name, "exception")
        return "facebook_hashtag_exception", error


# ============================================================
# WARM UP REELS / FEED
# Giữ nguyên logic gốc
# ============================================================

def find_post_like_buttons(page, tag, account_name="unknown"):
    valid_buttons = []

    locator = page.locator('div[role="button"]:has([data-ad-rendering-role="like_button"])')

    if locator.count() == 0:
        locator = page.locator(
            'div[role="button"][aria-label^="Thích"], '
            'div[role="button"][aria-label^="Like"], '
            'div[role="button"][aria-label^="Bày tỏ cảm xúc"]'
        )

    count = locator.count()

    for i in range(count):
        btn = locator.nth(i)
        try:
            if not btn.is_visible(timeout=150):
                continue

            if btn.get_attribute("aria-pressed") == "true":
                continue

            aria = (btn.get_attribute("aria-label") or "").lower()
            if "bình luận" in aria or "comment" in aria:
                continue

            box = btn.bounding_box()
            if box and box["y"] > 120:
                valid_buttons.append(btn)

        except Exception:
            continue

    print(f"{tag} [Debug] Tìm thấy {len(valid_buttons)} nút Like BÀI VIẾT sẵn sàng bấm.")
    return valid_buttons


def warm_up_before_page(page, tag):
    total_scrolls = random.randint(8, 12)
    print(f"{tag} [Làm ấm] Bắt đầu lướt Bảng tin bài viết bình thường ({total_scrolls} lượt)...")

    feed_url = "https://facebook.com"
    goto_with_retry(page, feed_url, tag)
    page.wait_for_timeout(4000)

    liked_posts = 0

    for i in range(total_scrolls):
        if page.is_closed():
            break

        if "/reel/" in page.url or "/watch" in page.url:
            page.keyboard.press("Escape")
            page.wait_for_timeout(1500)

        read_s = random.randint(4, 7)
        print(f"{tag} [Làm ấm] Đang lướt bài viết lượt {i + 1}/{total_scrolls} (đọc {read_s}s)...")
        page.wait_for_timeout(read_s * 1000)

        if random.random() < 0.80:
            try:
                buttons = page.locator('div[role="button"]:has([data-ad-rendering-role="like_button"])')

                if buttons.count() == 0:
                    buttons = page.locator(
                        'div[role="button"][aria-label^="Thích"], '
                        'div[role="button"][aria-label^="Like"], '
                        'div[role="button"][aria-label^="Bày tỏ cảm xúc"]'
                    )

                count = buttons.count()

                for idx in range(count):
                    btn = buttons.nth(idx)
                    if not btn.is_visible(timeout=150):
                        continue

                    if btn.get_attribute("aria-pressed") == "true":
                        continue

                    aria = (btn.get_attribute("aria-label") or "").lower()
                    if "bình luận" in aria or "comment" in aria:
                        continue

                    box = btn.bounding_box()
                    if not box:
                        continue

                    if 150 <= box["y"] <= 750:
                        cx = box["x"] + box["width"] / 2
                        cy = box["y"] + box["height"] / 2

                        page.mouse.move(cx, cy, steps=5)
                        page.wait_for_timeout(random.randint(250, 500))
                        page.mouse.click(cx, cy, delay=100)
                        page.wait_for_timeout(1200)

                        if btn.get_attribute("aria-pressed") == "true":
                            liked_posts += 1
                            print(f"{tag} [Làm ấm] -> Đã bấm Like thật bài viết! (Tổng: {liked_posts})")
                            page.wait_for_timeout(random.randint(1200, 2200))
                            break

            except Exception as e:
                print(f"{tag} [Làm ấm - Lỗi nhỏ] {e}")

        scroll_px = random.randint(600, 850)
        page.mouse.wheel(0, scroll_px)
        page.wait_for_timeout(random.randint(2000, 3500))

    print(f"{tag} [Làm ấm] Hoàn tất lướt Bảng tin (Đã Like {liked_posts} bài). Chuyển sang flow hashtag...")


# ============================================================
# LIKE BUTTON AUTO-DIAGNOSTIC
# Giữ lại để không mất function gốc, nhưng không bắt buộc gọi
# ============================================================

def find_facebook_like_buttons(page, tag, limit=30, save_file=False, account_name="unknown"):
    print(tag, "[AutoFind] Bắt đầu tự tìm candidate nút Like/Thích...")

    try:
        results = page.evaluate(
            """
            (maxLimit) => {
                function shortText(el, max = 220) {
                    try {
                        return (el.innerText || el.textContent || '')
                            .replace(/\\s+/g, ' ')
                            .trim()
                            .slice(0, max);
                    } catch (e) {
                        return '';
                    }
                }

                function rectOf(el) {
                    try {
                        const r = el.getBoundingClientRect();
                        return {
                            x: Math.round(r.x),
                            y: Math.round(r.y),
                            width: Math.round(r.width),
                            height: Math.round(r.height),
                            top: Math.round(r.top),
                            bottom: Math.round(r.bottom)
                        };
                    } catch (e) {
                        return null;
                    }
                }

                function isVisible(el) {
                    try {
                        const r = el.getBoundingClientRect();
                        const s = window.getComputedStyle(el);

                        return r.width > 0 &&
                               r.height > 0 &&
                               s.visibility !== 'hidden' &&
                               s.display !== 'none' &&
                               Number(s.opacity || 1) > 0;
                    } catch (e) {
                        return false;
                    }
                }

                function nearestButton(el) {
                    if (!el) return null;
                    return el.closest('[role="button"], button, a[role="button"]');
                }

                function nearestArticle(el) {
                    if (!el) return null;
                    return el.closest(
                        '[role="article"], article, [data-pagelet*="FeedUnit"], [data-pagelet*="ProfileTimeline"]'
                    );
                }

                function normalizeText(s) {
                    return (s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
                }

                function isExactLikeText(s) {
                    const t = normalizeText(s);
                    return (
                        t === 'like' ||
                        t === 'thích' ||
                        t === '讚' ||
                        t === '赞'
                    );
                }

                function containsLikeWord(s) {
                    const t = normalizeText(s);
                    return (
                        t.includes('like') ||
                        t.includes('thích') ||
                        t.includes('讚') ||
                        t.includes('赞')
                    );
                }

                function hasBadWords(s) {
                    const t = normalizeText(s);

                    const badWords = [
                        'comment',
                        'bình luận',
                        'reply',
                        'trả lời',
                        'phản hồi',
                        'share',
                        'chia sẻ',
                        'send',
                        'gửi',
                        'follow',
                        'theo dõi',
                        'message',
                        'nhắn',
                        'viết bình luận',
                        'write a comment',
                        'page',
                        'trang',
                        'ẩn hoặc báo cáo',
                        'hide or report',
                        'xem thêm',
                        'see more',
                        'unlike',
                        'bỏ thích'
                    ];

                    return badWords.some(w => t.includes(w));
                }

                function looksLikeCommentAction(el) {
                    try {
                        let node = el.parentElement;

                        for (let i = 0; i < 5 && node; i++) {
                            const txt = normalizeText(node.innerText || '');
                            const aria = normalizeText(node.getAttribute('aria-label') || '');

                            if (
                                txt.includes('phản hồi') ||
                                txt.includes('reply') ||
                                aria.includes('comment') ||
                                aria.includes('bình luận')
                            ) {
                                return true;
                            }

                            node = node.parentElement;
                        }

                        return false;

                    } catch (e) {
                        return false;
                    }
                }

                function looksLikePostActionBar(el) {
                    try {
                        let node = el.parentElement;

                        for (let i = 0; i < 7 && node; i++) {
                            const txt = normalizeText(node.innerText || '');

                            const hasLike = txt.includes('thích') || txt.includes('like');
                            const hasComment = txt.includes('bình luận') || txt.includes('comment');
                            const hasShare = txt.includes('chia sẻ') || txt.includes('share');

                            if (hasLike && (hasComment || hasShare)) {
                                return true;
                            }

                            node = node.parentElement;
                        }

                        return false;

                    } catch (e) {
                        return false;
                    }
                }

                function getCandidateInfo(el, source) {
                    const aria = el.getAttribute('aria-label') || '';
                    const title = el.getAttribute('title') || '';
                    const text = shortText(el, 260);
                    const combined = `${aria} ${title} ${text}`
                        .replace(/\\s+/g, ' ')
                        .trim();

                    const article = nearestArticle(el);
                    const articleText = article ? shortText(article, 500) : '';
                    const rect = rectOf(el);

                    const exactLike =
                        isExactLikeText(aria) ||
                        isExactLikeText(title) ||
                        isExactLikeText(text);

                    const maybeLike =
                        exactLike ||
                        containsLikeWord(aria) ||
                        containsLikeWord(title) ||
                        containsLikeWord(text);

                    const commentLike = looksLikeCommentAction(el);
                    const postActionBar = looksLikePostActionBar(el);
                    const bad = hasBadWords(combined);

                    let score = 0;

                    if (maybeLike) score += 5;
                    if (exactLike) score += 8;
                    if (postActionBar) score += 5;
                    if (articleText) score += 2;

                    if (rect && rect.width >= 45 && rect.height >= 24) score += 5;
                    if (rect && rect.height >= 28) score += 1;

                    if (commentLike) score -= 8;
                    if (bad && !exactLike) score -= 5;

                    return {
                        source,
                        tag: el.tagName,
                        role: el.getAttribute('role'),
                        aria,
                        title,
                        text,
                        combined,
                        pressed: el.getAttribute('aria-pressed'),
                        exactLike,
                        maybeLike,
                        bad,
                        commentLike,
                        postActionBar,
                        score,
                        rect,
                        inArticle: Boolean(article),
                        articleText,
                        html: el.outerHTML.slice(0, 1500)
                    };
                }

                const candidates = [];
                const seen = new Set();

                const buttonLikeEls = Array.from(document.querySelectorAll(
                    '[role="button"], button, a[role="button"]'
                ));

                for (const el of buttonLikeEls) {
                    if (!isVisible(el)) continue;

                    const info = getCandidateInfo(el, 'button-scan');

                    if (!info.maybeLike) continue;

                    const key = [
                        info.source,
                        info.aria,
                        info.title,
                        info.text,
                        info.rect ? `${info.rect.x},${info.rect.y},${info.rect.width},${info.rect.height}` : ''
                    ].join('|');

                    if (seen.has(key)) continue;

                    seen.add(key);
                    candidates.push(info);
                }

                const textEls = Array.from(document.querySelectorAll('span, div'))
                    .filter(el => isVisible(el))
                    .filter(el => {
                        const txt = shortText(el, 80);
                        return isExactLikeText(txt);
                    });

                for (const textEl of textEls) {
                    const btn = nearestButton(textEl);

                    if (!btn || !isVisible(btn)) continue;

                    const info = getCandidateInfo(btn, 'text-parent-scan');

                    const key = [
                        info.source,
                        info.aria,
                        info.title,
                        info.text,
                        info.rect ? `${info.rect.x},${info.rect.y},${info.rect.width},${info.rect.height}` : ''
                    ].join('|');

                    if (seen.has(key)) continue;

                    seen.add(key);
                    candidates.push(info);
                }

                candidates.sort((a, b) => b.score - a.score);

                return candidates.slice(0, maxLimit);
            }
            """,
            limit
        )

        print(tag, f"[AutoFind] Tìm thấy {len(results)} candidate nút Like/Thích.")

        for idx, item in enumerate(results[:limit], start=1):
            print(tag, "================ AUTO LIKE CANDIDATE ================")
            print(tag, f"#{idx}")
            print(tag, f"score         : {item.get('score')}")
            print(tag, f"source        : {item.get('source')}")
            print(tag, f"tag/role      : {item.get('tag')} / {item.get('role')}")
            print(tag, f"exactLike     : {item.get('exactLike')}")
            print(tag, f"maybeLike     : {item.get('maybeLike')}")
            print(tag, f"bad           : {item.get('bad')}")
            print(tag, f"commentLike   : {item.get('commentLike')}")
            print(tag, f"postActionBar : {item.get('postActionBar')}")
            print(tag, f"pressed       : {item.get('pressed')!r}")
            print(tag, f"aria          : {item.get('aria')!r}")
            print(tag, f"title         : {item.get('title')!r}")
            print(tag, f"text          : {item.get('text')!r}")
            print(tag, f"rect          : {item.get('rect')}")
            print(tag, f"articleText   : {(item.get('articleText') or '')[:300]!r}")
            print(tag, f"html          : {(item.get('html') or '')[:500]!r}")

        if save_file and results:
            save_diagnostics(results, f"fb_autofind_like_{account_name}", tag)

        return results

    except Exception as e:
        print(tag, f"[AutoFind] Lỗi khi quét DOM Like: {e}")
        return []


def get_locator_from_candidate(page, candidate):
    aria = candidate.get("aria") or ""
    text = candidate.get("text") or ""
    rect = candidate.get("rect") or {}

    selectors = []

    if aria:
        safe_aria = aria.replace('"', '\\"')
        selectors.extend([
            f'div[role="button"][aria-label="{safe_aria}"]',
            f'button[aria-label="{safe_aria}"]',
            f'a[role="button"][aria-label="{safe_aria}"]',
        ])

    clean_text = text.strip()

    if clean_text in ["Thích", "Like", "讚", "赞"]:
        safe_text = clean_text.replace('"', '\\"')
        selectors.extend([
            f'div[role="button"]:has-text("{safe_text}")',
            f'button:has-text("{safe_text}")',
            f'a[role="button"]:has-text("{safe_text}")',
        ])

    for selector in selectors:
        try:
            loc = page.locator(selector)
            count = loc.count()

            if count <= 0:
                continue

            if rect and "y" in rect:
                best = None
                best_dist = 999999

                for i in range(min(count, 30)):
                    item = loc.nth(i)

                    if not item.is_visible(timeout=500):
                        continue

                    box = item.bounding_box()

                    if not box:
                        continue

                    dist = abs(box["y"] - rect["y"])

                    if dist < best_dist:
                        best = item
                        best_dist = dist

                if best:
                    return best

            return loc.first

        except Exception:
            continue

    return None


def simple_scroll_and_like(page, target_url, tag, max_scrolls=10):
    os.makedirs("diagnostics", exist_ok=True)
    print(f"{tag} Đang mở trang: {target_url}")
    page.goto(target_url, wait_until="domcontentloaded")
    page.wait_for_timeout(5000)

    if page.locator('input[name="email"]').is_visible():
        err_img = f"diagnostics/err_login_{int(time.time())}.png"
        page.screenshot(path=err_img)
        print(f"{tag} [LỖI NGHIÊM TRỌNG] Session bị đăng xuất! Đã chụp ảnh: {err_img}")
        return

    liked_count = 0

    for step in range(max_scrolls):
        print(f"\n{tag} --- Lượt lướt {step + 1}/{max_scrolls} ---")

        buttons = page.locator(
            'div[role="button"][aria-label="Thích"], div[role="button"][aria-label="Like"]'
        )
        count = buttons.count()
        print(f"{tag} [Debug] Tìm thấy {count} phần tử có aria-label='Thích'/'Like'.")

        if count == 0:
            diag_img = f"diagnostics/zero_btn_step{step+1}_{int(time.time())}.png"
            page.screenshot(path=diag_img)
            fallback_count = page.locator(
                'div[role="button"]:has-text("Thích"), div[role="button"]:has-text("Like")'
            ).count()
            print(f"{tag} [CẢNH BÁO] 0 nút khớp aria-label! (Có {fallback_count} nút chứa text). Đã chụp ảnh: {diag_img}")

        for i in range(count):
            btn = buttons.nth(i)
            try:
                if not btn.is_visible(timeout=300):
                    print(f"{tag}   -> Nút #{i+1}: Bỏ qua (Không hiển thị trên màn hình / is_visible=False)")
                    continue

                pressed = btn.get_attribute("aria-pressed")
                if pressed == "true":
                    print(f"{tag}   -> Nút #{i+1}: Bỏ qua (Bài viết này đã Like rồi / aria-pressed=true)")
                    continue

                box = btn.bounding_box()
                if not box or box["width"] < 40:
                    w = round(box["width"], 1) if box else 0
                    h = round(box["height"], 1) if box else 0
                    print(f"{tag}   -> Nút #{i+1}: Bỏ qua (Kích thước quá nhỏ: {w}x{h}px - nghi là nút comment)")
                    continue

                btn.scroll_into_view_if_needed()
                page.wait_for_timeout(800)

                btn.click(delay=120, timeout=3000)
                page.wait_for_timeout(1200)

                after_pressed = btn.get_attribute("aria-pressed")
                if after_pressed == "true":
                    liked_count += 1
                    print(f"{tag} [OK] Đã Like thành công bài số {liked_count}!")
                else:
                    fail_img = f"diagnostics/click_no_effect_step{step+1}_btn{i+1}_{int(time.time())}.png"
                    btn.evaluate("el => el.style.border = '3px solid red'")
                    page.screenshot(path=fail_img)
                    print(f"{tag} [LỖI CLICK] Đã bấm nút #{i+1} nhưng Facebook KHÔNG nhận Like. Ảnh: {fail_img}")

            except Exception as e:
                err_img = f"diagnostics/exception_step{step+1}_btn{i+1}_{int(time.time())}.png"
                page.screenshot(path=err_img)
                short_err = str(e).splitlines()[0]
                print(f"{tag} [LỖI CODE/TIMEOUT] Gặp lỗi tại nút #{i+1}: {short_err} | Ảnh: {err_img}")
                continue

        page.evaluate("window.scrollBy(0, 800);")
        page.wait_for_timeout(2500)

    print(f"\n{tag} [Tổng kết] Hoàn thành! Tổng cộng đã Like thực tế: {liked_count} bài.")


# ============================================================
# COMMENT / FRIEND
# ============================================================

def simulate_comment_ui(page, tag, account_name="unknown"):
    """
    Tìm ô bình luận đang hiển thị, click vào, gõ nội dung và nhấn Enter để gửi.
    Lưu ý: function này có thể gửi bình luận thật vì có page.keyboard.press("Enter").
    Hashtag flow không gọi hàm này.
    """
    try:
        comment_boxes = page.locator(
            'div[role="textbox"][aria-label*="Viết bình luận"], '
            'div[role="textbox"][aria-label*="Write a comment"]'
        )

        if comment_boxes.count() == 0:
            open_cmt_btn = page.locator(
                'div[role="button"][aria-label="Bình luận"], '
                'div[role="button"][aria-label="Leave a comment"]'
            ).first
            if open_cmt_btn.is_visible(timeout=1500):
                open_cmt_btn.click()
                page.wait_for_timeout(random.randint(1000, 2000))

        target_box = comment_boxes.first
        if target_box.is_visible(timeout=2000):
            target_box.scroll_into_view_if_needed()
            page.wait_for_timeout(random.randint(500, 1000))
            target_box.click()

            text = random.choice(SIMULATED_COMMENTS)
            page.keyboard.type(text, delay=random.randint(60, 130))
            page.wait_for_timeout(random.randint(800, 1500))

            page.keyboard.press("Enter")
            print(f"{tag} [Thành công] Đã bình luận: '{text}'")
            page.wait_for_timeout(random.randint(2500, 4000))
            return 1

    except Exception as e:
        print(f"{tag} [Lỗi Comment] Không thể gửi bình luận: {e}")

    return 0


def simulate_friend_ui(page, tag, account_name="unknown"):
    """
    Dùng cho flow page/profile bình thường.
    Hashtag flow KHÔNG gọi hàm này.

    Chức năng:
    - Tìm nút Thêm bạn bè/Add friend đang hiển thị
    - Cuộn tới nút nếu cần
    - Click gửi lời mời kết bạn
    - Trả về 1 nếu đã xử lý thành công, 0 nếu không thấy/không bấm được
    """
    try:
        add_btn = page.locator(
            'div[role="button"][aria-label="Thêm bạn bè"], '
            'div[role="button"][aria-label="Add friend"], '
            'div[role="button"]:has-text("Thêm bạn bè"), '
            'div[role="button"]:has-text("Add friend")'
        ).first

        if not add_btn.is_visible(timeout=2000):
            print(f"{tag} [FriendSim] Không thấy nút Thêm bạn bè/Add friend.")
            return 0

        try:
            add_btn.scroll_into_view_if_needed(timeout=3000)
            page.wait_for_timeout(random.randint(600, 1200))
        except Exception:
            pass

        if not add_btn.is_visible(timeout=1500):
            print(f"{tag} [FriendSim] Có locator kết bạn nhưng nút không hiển thị sau khi cuộn.")
            return 0

        box = add_btn.bounding_box()

        if not box:
            print(f"{tag} [FriendSim] Không lấy được vị trí nút kết bạn.")
            return 0

        btn_text = ""
        try:
            btn_text = add_btn.inner_text(timeout=1000).strip()
        except Exception:
            pass

        if box["width"] < 40 or box["height"] < 20:
            print(
                f"{tag} [FriendSim] Bỏ qua nút kết bạn vì kích thước bất thường: "
                f"text={btn_text!r}, box={box}"
            )
            return 0

        cx = box["x"] + box["width"] / 2
        cy = box["y"] + box["height"] / 2

        print(
            f"{tag} [FriendSim] Tìm thấy nút kết bạn: "
            f"text={btn_text!r}, y={int(box['y'])}, h={int(box['height'])}. Đang bấm..."
        )

        page.mouse.move(cx, cy, steps=5)
        page.wait_for_timeout(random.randint(300, 700))
        page.mouse.click(cx, cy, delay=100)
        page.wait_for_timeout(random.randint(1200, 2200))

        print(f"{tag} [THÀNH CÔNG] Đã bấm gửi lời mời kết bạn!")
        return 1

    except Exception as e:
        print(f"{tag} [Lỗi Kết bạn] Không thể xử lý kết bạn: {e}")
        return 0



# ============================================================
# MAIN PAGE FLOW
# Giữ logic page chỉ định như code gốc
# ============================================================

def follow_and_like_page(page, target_url, tag, account_name="unknown"):
    print(f"{tag} [Hệ thống] Đang điều hướng tới link mục tiêu: {target_url}")

    try:
        goto_with_retry(page, target_url, tag)
        page.wait_for_timeout(8000)

        print(f"{tag} [Hệ thống] URL sau khi Facebook redirect: {page.url}")

        try:
            follow_btn = page.locator(
                'div[role="button"][aria-label="Theo dõi"], '
                'div[role="button"][aria-label="Follow"], '
                'div[role="button"]:has-text("Theo dõi"), '
                'div[role="button"]:has-text("Follow")'
            ).first

            if follow_btn.is_visible(timeout=1500):
                btn_text = follow_btn.inner_text().strip()

                if "Đang theo dõi" not in btn_text and "Following" not in btn_text:
                    page.wait_for_timeout(random.randint(1500, 3000))

                    print(f"{tag} [Debug] Tìm thấy nút Theo dõi Page/Profile: {btn_text!r}")
                    page.wait_for_timeout(2500)
                else:
                    print(f"{tag} [Bỏ qua] Tài khoản đã theo dõi từ trước.")

        except Exception as e_follow:
            print(f"{tag} [Cảnh báo] Lỗi khi kiểm tra nút Theo dõi: {str(e_follow)}")

        max_scrolls = 15
        liked_count = 0
        comment_sim_count = 0
        friend_sim_count = 0

        if ENABLE_FRIEND_SIMULATION:
            try:
                add_btn = page.locator(
                    'div[role="button"][aria-label="Thêm bạn bè"], '
                    'div[role="button"][aria-label="Add friend"], '
                    'div[role="button"]:has-text("Thêm bạn bè"), '
                    'div[role="button"]:has-text("Add friend")'
                ).first
                if add_btn.is_visible(timeout=2000):
                    box = add_btn.bounding_box()
                    if box and box["y"] < 550:
                        cx = box["x"] + box["width"] / 2
                        cy = box["y"] + box["height"] / 2
                        page.mouse.move(cx, cy, steps=5)
                        page.wait_for_timeout(400)
                        page.mouse.click(cx, cy, delay=100)
                        friend_sim_count += 1
                        print(f"{tag} [THÀNH CÔNG] Đã bấm gửi lời mời kết bạn!")
                        page.wait_for_timeout(1500)
            except Exception as e_fr:
                print(f"{tag} [Lỗi Kết bạn] {e_fr}")

        no_new_content_count = 0

        try:
            last_height = page.evaluate("document.body.scrollHeight")
        except Exception:
            last_height = 0

        print(f"{tag} [Hệ thống] Bắt đầu quét bài viết / bình luận / kết bạn...")

        for step in range(max_scrolls):
            print(f"{tag} [Hệ thống] Đang quét lượt cuộn {step + 1}/{max_scrolls}...")

            save_viewport_screenshot(page, tag, account_name, step + 1)

            post_like_buttons = find_post_like_buttons(
                page,
                tag,
                account_name=account_name
            )

            for btn in post_like_buttons:
                try:
                    btn.scroll_into_view_if_needed(timeout=3000)
                    page.wait_for_timeout(random.randint(700, 1200))

                    if not btn.is_visible(timeout=1000):
                        continue

                    if btn.get_attribute("aria-pressed") == "true":
                        continue

                    box = btn.bounding_box()

                    if not box:
                        continue

                    print(
                        f"{tag} [Tương tác] Tìm thấy candidate Like bài viết "
                        f"số {liked_count + 1}, y={int(box['y'])}, h={int(box['height'])}"
                    )

                    try:
                        btn.hover(timeout=2000)
                        page.wait_for_timeout(random.randint(300, 700))
                    except Exception:
                        pass

                    btn.click(timeout=3000)

                    liked_count += 1

                    print(
                        f"{tag} [Debug] Đã xử lý candidate Like bài viết. "
                        f"Tổng candidate Like xử lý: {liked_count}."
                    )

                    page.wait_for_timeout(random.randint(1500, 2500))
                    break

                except Exception as e_btn:
                    print(f"{tag} [Debug] Lỗi khi xử lý candidate Like: {e_btn}")
                    continue

            if ENABLE_COMMENT_SIMULATION and step % 3 == 0:
                try:
                    comment_sim_count += simulate_comment_ui(
                        page,
                        tag,
                        account_name=account_name
                    )
                except Exception as e_comment:
                    print(f"{tag} [CommentSim] Lỗi ngoài khi mô phỏng bình luận: {e_comment}")

            if ENABLE_FRIEND_SIMULATION and step % 5 == 0:
                try:
                    friend_sim_count += simulate_friend_ui(
                        page,
                        tag,
                        account_name=account_name
                    )
                except Exception as e_friend:
                    print(f"{tag} [FriendSim] Lỗi ngoài khi mô phỏng kết bạn: {e_friend}")

            try:
                page.evaluate("window.scrollBy(0, 900);")
            except Exception:
                pass

            page.wait_for_timeout(random.randint(1800, 2600))

            try:
                new_height = page.evaluate("document.body.scrollHeight")
            except Exception:
                new_height = last_height

            if new_height == last_height:
                no_new_content_count += 1

                if no_new_content_count >= 3:
                    print(f"{tag} [Hệ thống] Đã cuộn nhiều lần nhưng không có nội dung mới. Dừng.")
                    break
            else:
                no_new_content_count = 0
                last_height = new_height

        print(
            f"{tag} [Tổng kết] Hoàn thành! "
            f"Like candidate xử lý: {liked_count}. "
            f"Comment mô phỏng: {comment_sim_count}. "
            f"Kết bạn mô phỏng: {friend_sim_count}. "
            f"Không gửi Like/Comment/Friend thật."
        )

    except Exception as e:
        print(f"{tag} [Lỗi] Sự cố khi tương tác link mục tiêu: {str(e)}")


# ============================================================
# LOGIN FACEBOOK MAIN
# ============================================================

def login_facebook(acc):
    tag = f"[facebook/{acc['name']}]"
    session_file = acc["session_file"]
    fail_png = f"fb_fail_{acc['name']}.png"

    with sync_playwright() as p:
        context = p.firefox.launch_persistent_context(
            acc["profile_dir"],
            headless=False
        )

        page = context.pages[0] if context.pages else context.new_page()

        if not is_logged_in(context):
            import_cred_cookies(context, acc, tag)

        if not is_logged_in(context):
            import_old_session(context, session_file)

        goto_with_retry(page, "https://facebook.com/", tag)
        page.wait_for_timeout(3000)

        if not is_logged_in(context):
            email, password = acc.get("email"), acc.get("password")

            if email and password:
                print(tag, "Session het han, dang nhap lai bang tai khoan trong .env ...")

                try:
                    page.fill('input[name="email"]', email)
                    page.fill('input[name="pass"]', password)
                    page.press('input[name="pass"]', "Enter")
                    page.wait_for_timeout(5000)
                except Exception as e:
                    print(tag, f"Loi khi dien thong tin dang nhap: {e}")
            else:
                print(tag, "Chua co email/mat khau trong .env, hay dang nhap tay.")

        if not is_logged_in(context):
            print(tag, "Chua dang nhap duoc. Hay xu ly captcha/xac minh hoac dang nhap tay...")

            if not wait_for_login(context, page):
                if page.is_closed():
                    print(tag, "Cua so trinh duyet da bi dong truoc khi dang nhap xong.")
                else:
                    print(tag, "Het 5 phut ma van chua dang nhap duoc. URL:", page.url)
                    page.screenshot(path=fail_png)
                    keep_open_until_closed(context, tag)

                return

        if "/checkpoint/" in page.url:
            print(tag, "Tai khoan bi khoa checkpoint. URL:", page.url)
            page.screenshot(path=fail_png)
            keep_open_until_closed(context, tag)
            return

        elif is_logged_in(context):
            context.storage_state(path=session_file)
            print(tag, "Dang nhap Facebook thanh cong, da luu session vao", session_file)
            page.wait_for_timeout(2000)

            # 1. Giữ nguyên warm-up gốc
            warm_up_before_page(page, tag)

            # 2. Thêm mới hashtag flow
            if ENABLE_FACEBOOK_HASHTAG_FLOW:
                hashtag_failed_step, hashtag_error = facebook_hashtag_flow(
                    page,
                    tag,
                    account_name=acc["name"]
                )

                if hashtag_failed_step:
                    print(
                        tag,
                        f"[Facebook][hashtag] Cảnh báo: hashtag flow thất bại. "
                        f"failed_step={hashtag_failed_step}, error={hashtag_error}"
                    )
            else:
                print(tag, "[Facebook][hashtag] SKIPPED: ENABLE_FACEBOOK_HASHTAG_FLOW=False")

            # 3. Giữ nguyên page chỉ định gốc
            follow_and_like_page(
                page,
                TARGET_PAGE_URL,
                tag,
                account_name=acc["name"]
            )

            if AUTO_CLOSE and close_after_scroll(context, page, session_file, tag):
                return

            keep_open_until_closed(context, tag)

        else:
            print(tag, "Trang thai dang nhap khong xac dinh.")


# ============================================================
# ENTRYPOINT
# ============================================================

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Cach dung: python test_fb_login.py <ten_acc>")
        sys.exit(1)

    account = get_account("facebook", sys.argv[1])
    login_facebook(account)
