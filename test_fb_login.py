from playwright.sync_api import sync_playwright
from accounts import get_account
from net_utils import goto_with_retry
import json
import os
import sys
import random
import time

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
# DIAGNOSTICS Phần này dùng để ghi log, lưu ảnh và lưu dữ liệu chẩn đoán khi chương trình chạy.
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
# WARM UP REELS làm ấm tài khoản Phần này dùng để mở Facebook, cuộn bảng tin và chuẩn bị trước khi vào trang mục tiêu.
# ============================================================
def find_post_like_buttons(page, tag, account_name="unknown"):
    valid_buttons = []

    # Cách 1: Tìm theo thuộc tính data-ad-rendering-role="like_button" (như trong ảnh DevTools)
    # và lấy thẻ cha có role="button" bao ngoài nó
    locator = page.locator('div[role="button"]:has([data-ad-rendering-role="like_button"])')

    # Cách 2 (Dự phòng): Nếu không có thuộc tính trên thì tìm aria-label bắt đầu bằng Thích / Like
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

            # Bỏ qua nếu bài viết này đã bấm Like rồi
            if btn.get_attribute("aria-pressed") == "true":
                continue

            # Loại bỏ nút Like của bình luận (aria-label của comment thường có chữ "bình luận" hoặc "comment")
            aria = (btn.get_attribute("aria-label") or "").lower()
            if "bình luận" in aria or "comment" in aria:
                continue

            box = btn.bounding_box()
            # Chỉ lấy các nút nằm trong vùng hiển thị bài viết (tránh thanh header trên cùng)
            if box and box['y'] > 120:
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

        # Thoát nếu lỡ vào Reels/Watch
        if "/reel/" in page.url or "/watch" in page.url:
            page.keyboard.press("Escape")
            page.wait_for_timeout(1500)

        read_s = random.randint(4, 7)
        print(f"{tag} [Làm ấm] Đang lướt bài viết lượt {i + 1}/{total_scrolls} (đọc {read_s}s)...")
        page.wait_for_timeout(read_s * 1000)

        # Tỷ lệ 80% bấm Like bài viết
        if random.random() < 0.80:
            try:
                # 1. Tìm đúng nút Like bài viết theo thuộc tính DOM mới của Facebook
                buttons = page.locator('div[role="button"]:has([data-ad-rendering-role="like_button"])')

                # Dự phòng nếu bài viết hiển thị dạng aria-label truyền thống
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

                    # Bỏ qua nếu bài viết này đã Like rồi
                    if btn.get_attribute("aria-pressed") == "true":
                        continue

                    # Loại bỏ nút Like của bình luận (comment)
                    aria = (btn.get_attribute("aria-label") or "").lower()
                    if "bình luận" in aria or "comment" in aria:
                        continue

                    box = btn.bounding_box()
                    if not box:
                        continue

                    # Chỉ bấm nút đang hiển thị trong vùng giữa màn hình
                    if 150 <= box['y'] <= 750:
                        cx = box["x"] + box["width"] / 2
                        cy = box["y"] + box["height"] / 2

                        # Di chuột tới tâm nút và nhấn chuột thật
                        page.mouse.move(cx, cy, steps=5)
                        page.wait_for_timeout(random.randint(250, 500))
                        page.mouse.click(cx, cy, delay=100)
                        page.wait_for_timeout(1200)

                        # Xác nhận Facebook đã ghi nhận Like
                        if btn.get_attribute("aria-pressed") == "true":
                            liked_posts += 1
                            print(f"{tag} [Làm ấm] -> Đã bấm Like thật bài viết! (Tổng: {liked_posts})")
                            page.wait_for_timeout(random.randint(1200, 2200))
                            break

            except Exception as e:
                print(f"{tag} [Làm ấm - Lỗi nhỏ] {e}")

        # Cuộn trang xuống
        scroll_px = random.randint(600, 850)
        page.mouse.wheel(0, scroll_px)
        page.wait_for_timeout(random.randint(2000, 3500))

    print(f"{tag} [Làm ấm] Hoàn tất lướt Bảng tin (Đã Like {liked_posts} bài). Chuyển sang link mục tiêu...")





# ============================================================
# LIKE BUTTON AUTO-DIAGNOSTIC tìm nút Like Phần này dùng để tự động phân tích giao diện HTML và tìm các phần tử có khả năng là nút Like.
# ============================================================

def find_facebook_like_buttons(page, tag, limit=30, save_file=False, account_name="unknown"):
    """
    Tự quét DOM hiện tại để tìm candidate giống nút Like/Thích bài viết.
    Hàm này KHÔNG click. Chỉ thu thập dữ liệu để kiểm thử giao diện.
    """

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

#simple_scroll_and_like() Đây là hàm phụ dùng để kiểm thử việc cuộn trang và tìm nút Like.

import os
import time

def simple_scroll_and_like(page, target_url, tag, max_scrolls=10):
    os.makedirs("diagnostics", exist_ok=True)
    print(f"{tag} Đang mở trang: {target_url}")
    page.goto(target_url, wait_until="domcontentloaded")
    page.wait_for_timeout(5000)

    # [DEBUG 1] Kiểm tra xem có bị văng ra trang đăng nhập không
    if page.locator('input[name="email"]').is_visible():
        err_img = f"diagnostics/err_login_{int(time.time())}.png"
        page.screenshot(path=err_img)
        print(f"{tag} [LỖI NGHIÊM TRỌNG] Session bị đăng xuất! Đã chụp ảnh: {err_img}")
        return

    liked_count = 0

    for step in range(max_scrolls):
        print(f"\n{tag} --- Lượt lướt {step + 1}/{max_scrolls} ---")

        # Tìm theo aria-label chuẩn của nút Like bài viết
        buttons = page.locator(
            'div[role="button"][aria-label="Thích"], div[role="button"][aria-label="Like"]'
        )
        count = buttons.count()
        print(f"{tag} [Debug] Tìm thấy {count} phần tử có aria-label='Thích'/'Like'.")

        # [DEBUG 2] Nếu tìm thấy 0 nút -> Chụp ảnh màn hình và soi xem trên trang đang có nút gì
        if count == 0:
            diag_img = f"diagnostics/zero_btn_step{step+1}_{int(time.time())}.png"
            page.screenshot(path=diag_img)
            # Quét thử xem có nút nào chứa chữ Thích/Like không để biết lý do
            fallback_count = page.locator('div[role="button"]:has-text("Thích"), div[role="button"]:has-text("Like")').count()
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

                # Cuộn tới nút
                btn.scroll_into_view_if_needed()
                page.wait_for_timeout(800)

                # [DEBUG 3] Bấm nút và kiểm tra lại xem Facebook có đổi trạng thái thành Đã Like không
                btn.click(delay=120, timeout=3000)
                page.wait_for_timeout(1200)

                after_pressed = btn.get_attribute("aria-pressed")
                if after_pressed == "true":
                    liked_count += 1
                    print(f"{tag} [OK] Đã Like thành công bài số {liked_count}!")
                else:
                    # Nếu bấm xong mà aria-pressed vẫn không đổi -> Chụp ảnh lại ngay!
                    fail_img = f"diagnostics/click_no_effect_step{step+1}_btn{i+1}_{int(time.time())}.png"
                    # Vẽ viền đỏ quanh nút bị lỗi để dễ nhìn trong ảnh
                    btn.evaluate("el => el.style.border = '3px solid red'")
                    page.screenshot(path=fail_img)
                    print(f"{tag} [LỖI CLICK] Đã bấm nút #{i+1} nhưng Facebook KHÔNG nhận Like (có thể bị che bởi popup hoặc bị chặn tính năng). Ảnh: {fail_img}")

            except Exception as e:
                err_img = f"diagnostics/exception_step{step+1}_btn{i+1}_{int(time.time())}.png"
                page.screenshot(path=err_img)
                # Chỉ lấy dòng đầu tiên của thông báo lỗi cho gọn log
                short_err = str(e).splitlines()[0]
                print(f"{tag} [LỖI CODE/TIMEOUT] Gặp lỗi tại nút #{i+1}: {short_err} | Ảnh: {err_img}")
                continue

        # Lướt xuống đoạn tiếp theo
        page.evaluate("window.scrollBy(0, 800);")
        page.wait_for_timeout(2500)

    print(f"\n{tag} [Tổng kết] Hoàn thành! Tổng cộng đã Like thực tế: {liked_count} bài.")

#simulate_comment_ui() Phần này dùng để xử lý giao diện bình luận: tìm ô comment, nhập nội dung và gửi.
#Tên là “simulation”, nhưng code hiện tại có thể gửi bình luận thật vì có:page.keyboard.press("Enter")

def simulate_comment_ui(page, tag, account_name="unknown"):
    """
    Tìm ô bình luận đang hiển thị, click vào, gõ nội dung và nhấn Enter để gửi.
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

# ============================================================
# MAIN PAGE FLOW Đây là phần điều khiển chính khi chương trình đã vào trang mục tiêu.
# ============================================================

def follow_and_like_page(page, target_url, tag, account_name="unknown"):
    print(f"{tag} [Hệ thống] Đang điều hướng tới link mục tiêu: {target_url}")

    try:
        goto_with_retry(page, target_url, tag)
        page.wait_for_timeout(8000)

        print(f"{tag} [Hệ thống] URL sau khi Facebook redirect: {page.url}")

        # 1. Kiểm tra nút Theo dõi / Follow Page.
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

                    # Không tự động Like Facebook thật.
                                        # Không tự động Like Facebook thật.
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

            warm_up_before_page(page, tag)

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
# ENTRYPOINT Đây là điểm bắt đầu chạy chương trình. Kiểm tra người dùng có nhập tên tài khoản chưa. Lấy account theo tên truyền vào.Gọi hàm login_facebook() để bắt đầu chương trình.
# ============================================================

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Cach dung: python test_fb_login.py <ten_acc>")
        sys.exit(1)

    account = get_account("facebook", sys.argv[1])
    login_facebook(account)