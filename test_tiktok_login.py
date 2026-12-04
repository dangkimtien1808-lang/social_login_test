from playwright.sync_api import sync_playwright
from accounts import get_account
from net_utils import goto_with_retry
import sys
import random
import os
import json
import time


# ============================================================
# CONFIG
# ============================================================

# 目標 TikTok 連結。
# 可以是 profile：
# TARGET_TIKTOK_URL = "https://www.tiktok.com/@username"
#
# 或是特定影片連結：
# TARGET_TIKTOK_URL = "https://www.tiktok.com/@username/video/1234567890"
TARGET_TIKTOK_URL = "https://www.tiktok.com/@danggiaanh18"

# 執行完畢後自動關閉瀏覽器。
# 若想保留視窗以便手動檢查，請設為 False。
AUTO_CLOSE = True

# 保留原本的瀏覽 + 按讚部分，此設定只開啟/關閉後續的附加流程。
ENABLE_TIKTOK_TARGET_FLOW = True

# 附加功能。
ENABLE_TIKTOK_FOLLOW = True
ENABLE_TIKTOK_COMMENT = True

# 進入指定頁面後要處理的影片數量。
TIKTOK_TARGET_VIDEO_COUNT = 8

# 範例留言清單。
TIKTOK_COMMENTS = [
    "這部影片太棒了。",
    "內容很有趣。",
    "謝謝你的分享。",
    "我看過這部影片了。",
]


# ============================================================
# HASHTAG FLOW CONFIG
# ============================================================

# 新增：是否啟用 TikTok hashtag 測試流程。
# 此流程只做 read-only diagnostic：
# - 開啟 hashtag
# - 檢查 CAPTCHA
# - 檢查是否有影片
# - 開啟第一部影片
# - 觀看/切換影片
# - 記錄成功或失敗
#
# 注意：此流程不會 like、不會 follow、不會 comment、不會解 CAPTCHA。
ENABLE_TIKTOK_HASHTAG_FLOW = True

# Hashtag URL 清單。
# 請自行改成你要測試的 hashtag。
TIKTOK_HASHTAG_URLS = [
    "https://www.tiktok.com/tag/viral",
]

# 每次 hashtag flow 要測試觀看的影片數量。
TIKTOK_HASHTAG_VIDEO_COUNT = 6


# ============================================================
# JOB RESULT（從 dashboard/scheduler 執行時使用）
# 後端會傳入 JOB_RESULT_PATH；手動執行時沒有此變數則略過，腳本照原本方式執行。
# ============================================================

def write_job_result(result_path, ok, platform, account, completed_steps=None, failed_step=None, error=None):
    if not result_path:
        return

    data = {
        "ok": bool(ok),
        "status": "success" if ok else "failed",
        "platform": platform,
        "account": account,
        "completed_steps": list(completed_steps or []),
        "failed_step": failed_step,
        "error": error,
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }

    try:
        os.makedirs(os.path.dirname(result_path) or ".", exist_ok=True)
        tmp = result_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, result_path)
    except Exception as e:
        print("[警告]", f"無法寫入 job result：{e}")


def _step(job, name):
    if job is not None:
        job["current_step"] = name


def _done(job, *names):
    if job is not None:
        job["completed_steps"].extend(names or [job["current_step"]])


def _finish(job, acc, ok, failed_step=None, error=None):
    write_job_result(
        job["result_path"], ok, "tiktok", acc["name"],
        completed_steps=job["completed_steps"],
        failed_step=failed_step,
        error=error,
    )
    job["written"] = True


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
    # 儲存最新的 session 後關閉瀏覽器。
    # 若視窗已被手動關閉則回傳 False。
    if page.is_closed():
        return False

    try:
        context.storage_state(path=session_file)
        print(tag, "瀏覽完畢，已更新 session 並自動關閉瀏覽器。")
        context.close()
        return True

    except Exception as e:
        print(tag, f"無法自動關閉瀏覽器：{e}")
        return False


def keep_open_until_closed(context, tag):
    # 從 dashboard/scheduler 執行（有 JOB_RESULT_PATH）時沒有人會關閉視窗
    # （伺服器使用 xvfb）-> 直接關閉讓行程結束，避免永久卡住。
    if os.environ.get("JOB_RESULT_PATH"):
        print(tag, "由後端執行中：直接關閉瀏覽器，而非等待手動關閉。")
        try:
            context.close()
        except Exception:
            pass
        return

    print(tag, "瀏覽器已開啟。想結束時請自行關閉視窗...")

    try:
        while any(not pg.is_closed() for pg in context.pages):
            context.pages[0].wait_for_timeout(1000)

    except Exception:
        pass


# =========================================================================
# 舊區塊：自動瀏覽 TIKTOK + 按讚的函式
# 此部分邏輯維持你目前的程式碼不變。
# =========================================================================

def auto_scroll_tiktok_videos(page, total_videos=15):
    print("[系統] 開始自動觀看 TikTok 影片的測試流程...")

    video_selector = '[data-e2e="recommend-list-item-container"]'

    try:
        page.wait_for_selector(video_selector, timeout=10000)
    except Exception:
        print("[ 警告 ] 影片介面載入稍慢，開始強制執行...")

    for i in range(total_videos):
        if page.is_closed():
            break

        print(f"\n--- 正在測試第 {i + 1}/{total_videos} 部影片 ---")

        watch_time = random.randint(6000, 12000)
        print(f"[*] 正在停留畫面以載入影片資料並檢查 UI：{watch_time / 1000} 秒...")
        page.wait_for_timeout(watch_time)

        if random.random() < 0.25:
            try:
                like_icon = page.locator('[data-e2e="like-icon"]').filter(has_text="").filter(visible=True).first

                if like_icon.is_visible():
                    svg_element = like_icon.locator('svg').first
                    is_already_liked = False

                    if svg_element.is_visible():
                        svg_class = svg_element.get_attribute("class") or ""
                        if "active" in svg_class.lower() or "color" in svg_class.lower():
                            is_already_liked = True

                    if not is_already_liked:
                        print("[互動] 命中隨機機率，開始對影片按讚...")
                        page.wait_for_timeout(random.randint(1000, 2000))
                        like_icon.click(force=True)
                        print("[成功] 已自動對 TikTok 影片按讚成功！")
                        page.wait_for_timeout(random.randint(1500, 2500))
                    else:
                        print("[略過] 系統記錄你先前已對此影片按讚。")
                else:
                    print("[警告] 在目前介面上找不到顯示中的讚按鈕。")

            except Exception as e:
                print(f"[處理錯誤] 無法操作讚按鈕：{str(e)}")

        print("[*] 按下向下方向鍵切換到下一部影片...")
        page.keyboard.press("ArrowDown")

        page.wait_for_timeout(random.randint(2500, 4000))

        try:
            current_loaded_cards = page.locator(video_selector).count()
            js_condition = f"document.querySelectorAll('{video_selector}').length >= {current_loaded_cards}"
            page.wait_for_function(js_condition, timeout=4000)
            print(f"[ 確認 ] 影片切換成功。已快取的影片區塊總數：{current_loaded_cards}")

        except Exception:
            pass

    print("[系統] 自動瀏覽 TikTok 影片流程結束。")


# =========================================================================
# 共用：CAPTCHA 偵測 / popup / 截圖
# =========================================================================

CAPTCHA_PAGE_TEXTS = ("drag the slider", "fit the puzzle")
CAPTCHA_DIALOG_TEXTS = ("captcha", "verify", "verification", "puzzle", "slider")


def detect_tiktok_captcha(page):
    """
    偵測畫面上是否有可見的 TikTok CAPTCHA。
    只讀取畫面，不點擊、不拖曳、不嘗試解題。
    回傳偵測到的特徵（字串），沒有則回傳空字串。
    """
    for frame in page.frames:
        try:
            for selector in ('[id*="captcha" i]', '[class*="captcha" i]', 'iframe[src*="captcha" i]'):
                if frame.locator(f"{selector} >> visible=true").count() > 0:
                    return selector
        except Exception:
            pass

        try:
            text = frame.locator("body").inner_text(timeout=2000).lower()
            for keyword in CAPTCHA_PAGE_TEXTS:
                if keyword in text:
                    return f"text:{keyword}"
        except Exception:
            pass

        try:
            dialogs = frame.locator('[role="dialog"] >> visible=true').all_inner_texts()
            text = " ".join(dialogs).lower()
            for keyword in CAPTCHA_DIALOG_TEXTS:
                if keyword in text:
                    return f"dialog:{keyword}"
        except Exception:
            pass

    return ""


def close_tiktok_popups(page, tag):
    """
    若出現 TikTok 常見的 popup 則將其關閉。
    CAPTCHA 也可能有 Close，點擊前會先檢查，避免關掉 CAPTCHA。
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
                signal = detect_tiktok_captcha(page)
                if signal:
                    print(f"{tag} [TikTok] captcha_required：偵測到 CAPTCHA（{signal}），不點擊 Close。")
                    return False

                btn.click(timeout=2000)
                print(f"{tag} [TikTok] 已關閉 popup：{selector}")
                page.wait_for_timeout(1000)
                return True

        except Exception:
            continue

    return False


def save_fail_screenshot(page, tag, account_name, step_name):
    try:
        os.makedirs("diagnostics", exist_ok=True)
        path = os.path.join("diagnostics", f"tiktok_fail_{account_name}_{step_name}_{int(time.time())}.png")
        page.screenshot(path=path, timeout=15000)
        print(f"{tag} [TikTok] 步驟 {step_name} 失敗，截圖已儲存至 {path}（URL：{page.url}）")
    except Exception as e:
        print(f"{tag} [TikTok] 步驟 {step_name} 失敗，且無法截圖：{e}")


def is_tiktok_video_url(url):
    return "/video/" in str(url)


# =========================================================================
# HASHTAG FLOW：read-only diagnostic
# =========================================================================

def go_to_tiktok_hashtag(page, hashtag_url, tag):
    """
    開啟 TikTok hashtag 頁面。
    回傳：
    - True, None
    - False, error
    """
    print(f"{tag} [TikTok][hashtag] ===== 開始開啟 hashtag =====")
    print(f"{tag} [TikTok][hashtag] 目標 hashtag URL：{hashtag_url}")

    try:
        goto_with_retry(page, hashtag_url, tag)
        page.wait_for_timeout(7000)

        close_tiktok_popups(page, tag)

        signal = detect_tiktok_captcha(page)
        if signal:
            print(f"{tag} [TikTok][hashtag] ❌ FAILED：開啟 hashtag 後偵測到 CAPTCHA（{signal}）")
            print(f"{tag} [TikTok][hashtag] current_url={page.url}")
            return False, f"captcha_required：開啟 hashtag 後 TikTok 要求 CAPTCHA。URL：{page.url}"

        print(f"{tag} [TikTok][hashtag] ✅ hashtag 頁面已開啟")
        print(f"{tag} [TikTok][hashtag] redirect 後目前 URL：{page.url}")
        return True, None

    except Exception as e:
        print(f"{tag} [TikTok][hashtag] ❌ FAILED：開啟 hashtag 發生錯誤：{type(e).__name__}: {e}")
        return False, f"{type(e).__name__}: {e}"


def count_hashtag_video_links(page, tag):
    selectors = [
        'a[href*="/video/"]',
        '[data-e2e="challenge-item"] a[href*="/video/"]',
        '[data-e2e="search_top-item"] a[href*="/video/"]',
        'div[data-e2e*="item"] a[href*="/video/"]',
    ]

    total = 0

    for selector in selectors:
        try:
            count = page.locator(selector).count()
            print(f"{tag} [TikTok][hashtag] selector count {selector} = {count}")
            total = max(total, count)
        except Exception as e:
            print(f"{tag} [TikTok][hashtag] selector count failed {selector}: {type(e).__name__}")

    return total


def open_first_video_on_hashtag(page, tag):
    """
    在 hashtag 頁面嘗試開啟第一部影片。
    """
    print(f"{tag} [TikTok][hashtag] 正在嘗試開啟 hashtag 上的第一部影片...")

    selectors = [
        'a[href*="/video/"]',
        '[data-e2e="challenge-item"] a[href*="/video/"]',
        '[data-e2e="search_top-item"] a[href*="/video/"]',
        'div[data-e2e*="item"] a[href*="/video/"]',
    ]

    for selector in selectors:
        try:
            item = page.locator(selector).filter(visible=True).first

            if item.is_visible(timeout=5000):
                print(f"{tag} [TikTok][hashtag] 找到影片 selector：{selector}")
                item.click(timeout=5000)
                page.wait_for_timeout(6000)

                signal = detect_tiktok_captcha(page)
                if signal:
                    print(f"{tag} [TikTok][hashtag] ❌ FAILED：開啟 hashtag 影片後出現 CAPTCHA（{signal}）")
                    return False

                if is_tiktok_video_url(page.url):
                    print(f"{tag} [TikTok][hashtag] ✅ 已成功開啟 hashtag 影片")
                    print(f"{tag} [TikTok][hashtag] video_url={page.url}")
                    return True

                print(f"{tag} [TikTok][hashtag] 已點擊影片，但目前 URL 不像 video URL：{page.url}")
                return True

        except Exception:
            continue

    print(f"{tag} [TikTok][hashtag] ❌ FAILED：無法開啟 hashtag 上的第一部影片。")
    return False


def debug_hashtag_flow(page, tag, account_name):
    """
    hashtag flow 失敗時的除錯資訊。
    只讀取畫面與截圖，不點擊任何元素。
    """
    print(f"{tag} [TikTok][hashtag][debug] ===== hashtag debug start =====")

    try:
        print(f"{tag} [TikTok][hashtag][debug] current_url={page.url.split('?')[0].split('#')[0]}")
    except Exception:
        pass

    try:
        print(f"{tag} [TikTok][hashtag][debug] title={page.title()[:120]!r}")
    except Exception:
        pass

    try:
        for selector in (
            'a[href*="/video/"]',
            '[data-e2e="challenge-item"]',
            '[data-e2e="search_top-item"]',
            '[id*="captcha" i]',
            '[class*="captcha" i]',
        ):
            print(f"{tag} [TikTok][hashtag][debug] count {selector} = {page.locator(selector).count()}")
    except Exception:
        pass

    try:
        body_text = page.locator("body").inner_text(timeout=5000)
        lines = [" ".join(line.split()) for line in body_text.splitlines()]
        lines = [line for line in lines if line][:15]
        print(f"{tag} [TikTok][hashtag][debug] visible_text_sample={lines}")
    except Exception as e:
        print(f"{tag} [TikTok][hashtag][debug] body text failed：{type(e).__name__}")

    try:
        os.makedirs("diagnostics", exist_ok=True)
        path = os.path.join(
            "diagnostics",
            f"tiktok_debug_{account_name}_hashtag_flow_{int(time.time())}.png"
        )
        page.screenshot(path=path, full_page=True, timeout=15000)
        print(f"{tag} [TikTok][hashtag][debug] 截圖：{path}")
    except Exception as e:
        print(f"{tag} [TikTok][hashtag][debug] 無法截圖：{e}")

    print(f"{tag} [TikTok][hashtag][debug] ===== hashtag debug end =====")


def interact_tiktok_hashtag(page, hashtag_urls, tag, account_name="unknown", job=None):
    """
    新增 hashtag diagnostic flow：
    - 開啟 hashtag
    - 檢查 CAPTCHA
    - 統計 video links
    - 開啟第一部影片
    - 觀看/切換數部影片
    - 不 like / 不 follow / 不 comment
    - 遇到 CAPTCHA 立即停止

    回傳：
    - 成功：(None, None)
    - 失敗：(failed_step, error)
    """
    print(f"{tag} [TikTok][hashtag] =======================================")
    print(f"{tag} [TikTok][hashtag] 開始 hashtag diagnostic flow")
    print(f"{tag} [TikTok][hashtag] 設定：video_count={TIKTOK_HASHTAG_VIDEO_COUNT}")
    print(f"{tag} [TikTok][hashtag] 注意：此 flow 不 like、不 follow、不 comment")
    print(f"{tag} [TikTok][hashtag] =======================================")

    if not hashtag_urls:
        print(f"{tag} [TikTok][hashtag] SKIPPED：尚未設定 TIKTOK_HASHTAG_URLS。")
        return None, None

    hashtag_url = random.choice(hashtag_urls)
    print(f"{tag} [TikTok][hashtag] 本次選擇 hashtag：{hashtag_url}")

    _step(job, "goto_hashtag")
    ok, error = go_to_tiktok_hashtag(page, hashtag_url, tag)
    if not ok:
        save_fail_screenshot(page, tag, account_name, "goto_hashtag")
        debug_hashtag_flow(page, tag, account_name)
        print(f"{tag} [TikTok][hashtag] RESULT=FAILED step=goto_hashtag error={error}")
        return "goto_hashtag", error
    _done(job)

    signal = detect_tiktok_captcha(page)
    if signal:
        save_fail_screenshot(page, tag, account_name, "hashtag_captcha")
        debug_hashtag_flow(page, tag, account_name)
        error = f"captcha_required：hashtag 頁面偵測到 CAPTCHA。URL：{page.url}"
        print(f"{tag} [TikTok][hashtag] RESULT=FAILED step=hashtag_captcha error={error}")
        return "hashtag_captcha", error

    _step(job, "hashtag_count_videos")
    video_count = count_hashtag_video_links(page, tag)
    print(f"{tag} [TikTok][hashtag] 可見 video link 最大數量：{video_count}")

    if video_count <= 0 and not is_tiktok_video_url(page.url):
        save_fail_screenshot(page, tag, account_name, "hashtag_no_videos")
        debug_hashtag_flow(page, tag, account_name)
        error = f"hashtag_no_videos：hashtag 頁面沒有找到任何 video link。URL：{page.url}"
        print(f"{tag} [TikTok][hashtag] RESULT=FAILED step=hashtag_no_videos error={error}")
        return "hashtag_no_videos", error

    _done(job)

    _step(job, "open_hashtag_first_video")
    if not is_tiktok_video_url(page.url):
        if open_first_video_on_hashtag(page, tag):
            _done(job)
        else:
            signal = detect_tiktok_captcha(page)
            if signal:
                save_fail_screenshot(page, tag, account_name, "hashtag_captcha")
                debug_hashtag_flow(page, tag, account_name)
                error = f"captcha_required：開啟 hashtag 第一部影片時偵測到 CAPTCHA。URL：{page.url}"
                print(f"{tag} [TikTok][hashtag] RESULT=FAILED step=hashtag_captcha error={error}")
                return "hashtag_captcha", error

            save_fail_screenshot(page, tag, account_name, "open_hashtag_first_video")
            debug_hashtag_flow(page, tag, account_name)
            error = f"無法開啟 hashtag 上的第一部影片。URL：{page.url}"
            print(f"{tag} [TikTok][hashtag] RESULT=FAILED step=open_hashtag_first_video error={error}")
            return "open_hashtag_first_video", error
    else:
        print(f"{tag} [TikTok][hashtag] 目前已經在 video URL，略過開啟第一部影片。")
        _done(job)

    watched_count = 0
    switched_count = 0

    _step(job, "watch_hashtag_videos")

    for step in range(TIKTOK_HASHTAG_VIDEO_COUNT):
        if page.is_closed():
            print(f"{tag} [TikTok][hashtag] 視窗已關閉，停止 hashtag flow。")
            break

        signal = detect_tiktok_captcha(page)
        if signal:
            save_fail_screenshot(page, tag, account_name, "hashtag_captcha")
            debug_hashtag_flow(page, tag, account_name)
            error = f"captcha_required：觀看 hashtag 影片時偵測到 CAPTCHA。URL：{page.url}"
            print(f"{tag} [TikTok][hashtag] RESULT=FAILED step=hashtag_captcha error={error}")
            return "hashtag_captcha", error

        print(f"{tag} [TikTok][hashtag] 正在觀看 hashtag 影片 {step + 1}/{TIKTOK_HASHTAG_VIDEO_COUNT}")
        print(f"{tag} [TikTok][hashtag] current_url={page.url}")

        watch_time = random.randint(6000, 12000)
        print(f"{tag} [TikTok][hashtag] 觀看影片 {watch_time / 1000:.1f} 秒")
        page.wait_for_timeout(watch_time)
        watched_count += 1

        try:
            print(f"{tag} [TikTok][hashtag] 切換到下一部影片。")
            page.keyboard.press("ArrowDown")
            page.wait_for_timeout(random.randint(2500, 4500))
            switched_count += 1
        except Exception as e:
            print(f"{tag} [TikTok][hashtag] 無法切換到下一部影片：{type(e).__name__}: {e}")
            break

    _done(job)

    print(f"{tag} [TikTok][hashtag] =======================================")
    print(f"{tag} [TikTok][hashtag] RESULT=SUCCESS")
    print(f"{tag} [TikTok][hashtag] hashtag_url={hashtag_url}")
    print(f"{tag} [TikTok][hashtag] found_video_links={video_count}")
    print(f"{tag} [TikTok][hashtag] watched_count={watched_count}")
    print(f"{tag} [TikTok][hashtag] switched_count={switched_count}")
    print(f"{tag} [TikTok][hashtag] like=0 follow=0 comment=0")
    print(f"{tag} [TikTok][hashtag] =======================================")

    return None, None


# =========================================================================
# 原本 target profile/video flow
# =========================================================================

def go_to_tiktok_target(page, target_url, tag):
    print(f"{tag} [TikTok] 正在開啟目標頁面：{target_url}")

    try:
        goto_with_retry(page, target_url, tag)
        page.wait_for_timeout(6000)

        close_tiktok_popups(page, tag)

        print(f"{tag} [TikTok] redirect 後目前的 URL：{page.url}")
        return True

    except Exception as e:
        print(f"{tag} [TikTok] 開啟目標頁面時發生錯誤：{e}")
        return False


def open_first_video_on_profile(page, tag):
    print(f"{tag} [TikTok] 正在嘗試開啟 profile 上的第一部影片...")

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
                print(f"{tag} [TikTok] 已開啟 profile 上的第一部影片。")
                page.wait_for_timeout(5000)
                return True

        except Exception:
            continue

    print(f"{tag} [TikTok] 無法開啟 profile 上的第一部影片。")
    return False


def follow_tiktok_target(page, tag):
    print(f"{tag} [TikTok] 正在檢查 Follow 按鈕...")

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
                print(f"{tag} [TikTok] 先前已 follow 或已是朋友。")
                return 0

            page.wait_for_timeout(random.randint(1200, 2400))
            btn.click(timeout=3000)

            print(f"{tag} [TikTok] 已點擊 Follow。")
            page.wait_for_timeout(random.randint(2000, 3500))
            return 1

        except Exception:
            continue

    print(f"{tag} [TikTok] 找不到合適的 Follow 按鈕。")
    return 0


def open_tiktok_comment_panel(page, tag):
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
                print(f"{tag} [TikTok] 已開啟留言區。")
                page.wait_for_timeout(random.randint(2000, 3500))
                return True

        except Exception:
            continue

    print(f"{tag} [TikTok] 找不到開啟留言的按鈕。")
    return False


def comment_current_tiktok_video(page, tag):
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
            print(f"{tag} [TikTok] 找不到留言輸入框。")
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
                    print(f"{tag} [TikTok] 已送出留言：{text!r}")
                    page.wait_for_timeout(random.randint(2500, 4000))
                    return 1

            except Exception:
                continue

        page.keyboard.press("Enter")
        print(f"{tag} [TikTok] 已嘗試用 Enter 送出留言：{text!r}")
        page.wait_for_timeout(random.randint(2500, 4000))
        return 1

    except Exception as e:
        print(f"{tag} [TikTok] 留言時發生錯誤：{e}")
        return 0


OPEN_FIRST_VIDEO_DEBUG_TEXTS = (
    "no videos", "no content", "hasn't posted", "private", "couldn't load", "couldn't find",
    "something went wrong", "log in", "captcha", "verify", "try again",
)


def debug_open_first_video(page, tag, account_name):
    def run(label, func):
        try:
            func()
        except Exception:
            print(f"{tag} [TikTok][debug] {label} 失敗")

    def log_url():
        print(f"{tag} [TikTok][debug] current_url={page.url.split('?')[0].split('#')[0]}")

    def log_title():
        print(f"{tag} [TikTok][debug] title={page.title()[:100]!r}")

    def log_counts():
        for selector in ('a[href*="/video/"]', '[data-e2e="user-post-item"]', '[id*="captcha"]'):
            print(f"{tag} [TikTok][debug] count {selector} = {page.locator(selector).count()}")

    def log_texts():
        text = page.locator("body").inner_text(timeout=5000).replace("\u2019", "'")
        lines = [" ".join(line.split()) for line in text.splitlines()]
        found = [
            line for line in dict.fromkeys(lines)
            if len(line) <= 80 and any(k in line.lower() for k in OPEN_FIRST_VIDEO_DEBUG_TEXTS)
        ]
        print(f"{tag} [TikTok][debug] visible_texts={found[:10]}")

    def shot(kind, full_page):
        path = os.path.join(
            "diagnostics",
            f"tiktok_debug_{account_name}_open_first_video_{kind}_{int(time.time())}.png"
        )
        page.screenshot(path=path, full_page=full_page, timeout=15000)
        print(f"{tag} [TikTok][debug] 截圖（{kind}）：{path}")

    def shot_scrolled():
        page.mouse.move(760, 620)
        page.mouse.wheel(0, 500)
        page.wait_for_timeout(1500)
        shot("scrolled", False)

    run("url", log_url)
    run("title", log_title)
    run("counts", log_counts)
    run("texts", log_texts)
    run("full_page", lambda: shot("full", True))

    if not detect_tiktok_captcha(page):
        run("scrolled", shot_scrolled)


def retry_open_first_video(page, tag):
    video_selector = '[data-e2e="user-post-item"], a[href*="/video/"]'

    def captcha_required(when):
        signal = detect_tiktok_captcha(page)
        if signal:
            print(f"{tag} [TikTok][retry] captcha_required：{when}偵測到 CAPTCHA（{signal}），停止重試。")
        return bool(signal)

    try:
        if captcha_required("重試前"):
            return False

        body_text = page.locator("body").inner_text(timeout=5000).lower()

        if "something went wrong" in body_text:
            print(f"{tag} [TikTok][retry] 影片分頁顯示 Something went wrong，重新載入 profile（僅一次）。")
            page.wait_for_timeout(5000)
            if captcha_required("重新載入前"):
                return False
            page.reload(wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(6000)
        else:
            print(f"{tag} [TikTok][retry] 影片可能尚未載入，再等待一次。")

        if captcha_required("重新載入/等待後"):
            return False

        page.mouse.move(760, 620)
        page.mouse.wheel(0, 400)

        try:
            page.locator(video_selector).first.wait_for(state="visible", timeout=10000)
        except Exception:
            if not captcha_required("捲動後"):
                print(f"{tag} [TikTok][retry] 重試後仍看不到影片。")
            return False

        if captcha_required("捲動後"):
            return False

        print(f"{tag} [TikTok][retry] 重試後已看到影片。")

    except Exception as e:
        print(f"{tag} [TikTok][retry] 重試失敗：{type(e).__name__}")
        return False

    return open_first_video_on_profile(page, tag)


def interact_tiktok_target(page, target_url, tag, account_name="unknown", job=None):
    print(f"{tag} [TikTok] 開始目標頁面的附加流程。")

    failure = (None, None)

    _step(job, "goto_target_profile")
    if not go_to_tiktok_target(page, target_url, tag):
        save_fail_screenshot(page, tag, account_name, "goto_target_profile")
        return "goto_target_profile", f"無法開啟目標頁面：{target_url}"
    _done(job)

    def stop_for_captcha(signal):
        print(f"{tag} [TikTok] TikTok captcha_required at open_first_video（{signal}）")
        save_fail_screenshot(page, tag, account_name, "open_first_video")
        debug_open_first_video(page, tag, account_name)
        print(f"{tag} [TikTok] 停止後續流程。")
        return "open_first_video", f"captcha_required：TikTok 要求 CAPTCHA 驗證，請手動處理。URL：{page.url}"

    signal = detect_tiktok_captcha(page)
    if signal:
        _step(job, "open_first_video")
        return stop_for_captcha(signal)

    followed_count = 0
    commented_count = 0
    comment_attempts = 0

    if ENABLE_TIKTOK_FOLLOW:
        _step(job, "follow_target")
        followed_count += follow_tiktok_target(page, tag)
        _done(job)

    if not is_tiktok_video_url(page.url):
        _step(job, "open_first_video")
        signal = detect_tiktok_captcha(page)
        if signal:
            return stop_for_captcha(signal)

        if open_first_video_on_profile(page, tag) or retry_open_first_video(page, tag):
            _done(job)
        else:
            signal = detect_tiktok_captcha(page)
            if signal:
                return stop_for_captcha(signal)

            print(f"{tag} [TikTok] TikTok profile videos not available on server/account")
            save_fail_screenshot(page, tag, account_name, "open_first_video")
            debug_open_first_video(page, tag, account_name)
            print(f"{tag} [TikTok] 停止後續流程。")
            return "open_first_video", f"無法開啟 profile 上的第一部影片。URL：{page.url}"

    page.wait_for_timeout(3000)
    _step(job, "comment_video" if ENABLE_TIKTOK_COMMENT else "watch_target_videos")

    for step in range(TIKTOK_TARGET_VIDEO_COUNT):
        if page.is_closed():
            break

        print(f"{tag} [TikTok] 正在處理目標影片 {step + 1}/{TIKTOK_TARGET_VIDEO_COUNT}")

        watch_time = random.randint(5000, 10000)
        print(f"{tag} [TikTok] 觀看影片 {watch_time / 1000:.1f} 秒")
        page.wait_for_timeout(watch_time)

        if ENABLE_TIKTOK_COMMENT and step % 3 == 0:
            comment_attempts += 1
            commented_count += comment_current_tiktok_video(page, tag)

            try:
                page.keyboard.press("Escape")
                page.wait_for_timeout(1200)
            except Exception:
                pass

        try:
            print(f"{tag} [TikTok] 切換到下一部影片。")
            page.keyboard.press("ArrowDown")
            page.wait_for_timeout(random.randint(2500, 4500))

        except Exception as e:
            print(f"{tag} [TikTok] 無法切換到下一部影片：{e}")
            break

    print(
        f"{tag} [TikTok] 附加流程總結："
        f"Follow={followed_count}, "
        f"Comment={commented_count}"
    )

    if failure[0] is None and comment_attempts and not commented_count:
        failure = ("comment_video", f"嘗試留言 {comment_attempts} 次，但一次都沒有送出成功。")
    elif failure[0] is None:
        _done(job)

    return failure


# ============================================================
# LOGIN TIKTOK MAIN
# ============================================================

def login_tiktok(acc):
    job = {
        "result_path": os.environ.get("JOB_RESULT_PATH"),
        "completed_steps": [],
        "current_step": "start",
        "written": False,
    }

    try:
        _login_tiktok_flow(acc, job)
    except Exception as e:
        _finish(job, acc, False, failed_step=job["current_step"], error=f"{type(e).__name__}: {e}")
        raise

    if not job["written"]:
        _finish(
            job,
            acc,
            False,
            failed_step=job["current_step"],
            error="自動化已結束，但無法確定結果。",
        )


def _login_tiktok_flow(acc, job):
    tag = f"[tiktok/{acc['name']}]"
    session_file = acc["session_file"]
    fail_png = f"tiktok_fail_{acc['name']}.png"

    with sync_playwright() as p:
        _step(job, "open_browser")
        context = p.chromium.launch_persistent_context(
            acc["profile_dir"],
            headless=False,
            channel="chrome",
        )

        page = context.pages[0] if context.pages else context.new_page()
        _done(job)

        _step(job, "load_session")
        if not is_logged_in(context) and acc.get("cookies"):
            context.add_cookies(acc["cookies"])
            print(tag, f"已從 .env 載入 {len(acc['cookies'])} 個 cookie")
        _done(job)

        _step(job, "check_login")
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
                    print(tag, f"填寫 TikTok 登入資訊時發生錯誤：{e}")

            else:
                print(tag, ".env 中尚無 email/密碼，請手動登入。")
                goto_with_retry(page, "https://www.tiktok.com/login", tag)

        if not is_logged_in(context):
            print(
                tag,
                "尚未能登入。請處理 captcha/驗證或在瀏覽器中手動登入"
                "（請勿關閉視窗）。完成後腳本會自動偵測..."
            )

            if not wait_for_login(context, page):
                if page.is_closed():
                    print(tag, "瀏覽器視窗在登入完成前已被關閉。")
                    _finish(
                        job,
                        acc,
                        False,
                        failed_step="check_login",
                        error="瀏覽器視窗在登入完成前被關閉。",
                    )

                else:
                    print(tag, "已過 5 分鐘仍未能登入。URL：", page.url)
                    page.screenshot(path=fail_png)
                    print(tag, "已將螢幕截圖儲存至", fail_png)
                    _finish(
                        job,
                        acc,
                        False,
                        failed_step="need_verification",
                        error=f"已過 5 分鐘仍未能登入（captcha/驗證）。URL：{page.url}",
                    )
                    keep_open_until_closed(context, tag)

                return

        if is_logged_in(context):
            context.storage_state(path=session_file)
            print(tag, "✅ TikTok 登入成功，已將 session 儲存至", session_file)
            _done(job)

            page.wait_for_timeout(3000)

            # ============================================================
            # 舊部分：維持原本的瀏覽 + 按讚
            # ============================================================
            _step(job, "auto_scroll_videos")
            auto_scroll_tiktok_videos(page, total_videos=20)
            _done(job)

            # ============================================================
            # 新部分：附加流程
            # 1. Hashtag diagnostic flow：新增，read-only，有完整 log
            # 2. Target profile flow：保留原本邏輯
            # ============================================================
            hashtag_failed_step, hashtag_error = None, None
            target_failed_step, target_error = None, None

            if ENABLE_TIKTOK_HASHTAG_FLOW:
                hashtag_failed_step, hashtag_error = interact_tiktok_hashtag(
                    page,
                    TIKTOK_HASHTAG_URLS,
                    tag,
                    account_name=acc["name"],
                    job=job,
                )
            else:
                print(tag, "[TikTok][hashtag] SKIPPED：ENABLE_TIKTOK_HASHTAG_FLOW=False")

            if ENABLE_TIKTOK_TARGET_FLOW:
                target_failed_step, target_error = interact_tiktok_target(
                    page,
                    TARGET_TIKTOK_URL,
                    tag,
                    account_name=acc["name"],
                    job=job,
                )
            else:
                print(tag, "[TikTok] SKIPPED：ENABLE_TIKTOK_TARGET_FLOW=False")

            _step(job, "save_session")
            if AUTO_CLOSE and close_after_scroll(context, page, session_file, tag):
                _done(job, "save_session", "close_browser")

                # 優先回報 target profile 的錯誤，因為這是原本主要流程。
                # 若 target 沒錯，再回報 hashtag 的錯誤。
                if target_failed_step:
                    _finish(job, acc, False, failed_step=target_failed_step, error=target_error)
                elif hashtag_failed_step:
                    _finish(job, acc, False, failed_step=hashtag_failed_step, error=hashtag_error)
                else:
                    _finish(job, acc, True)

                return

            if target_failed_step:
                _finish(job, acc, False, failed_step=target_failed_step, error=target_error)
            elif hashtag_failed_step:
                _finish(job, acc, False, failed_step=hashtag_failed_step, error=hashtag_error)
            elif AUTO_CLOSE:
                _finish(
                    job,
                    acc,
                    False,
                    failed_step="close_browser",
                    error="無法自動儲存 session/關閉瀏覽器（視窗可能已被手動關閉）。",
                )

        else:
            print(tag, "❌ TikTok 登入失敗")
            print(tag, "目前的 URL：", page.url)
            page.screenshot(path=fail_png)
            print(tag, "已將螢幕截圖儲存至", fail_png)
            _finish(
                job,
                acc,
                False,
                failed_step="check_login",
                error=f"TikTok 登入失敗。URL：{page.url}",
            )

        keep_open_until_closed(context, tag)

        if not job["written"]:
            _done(job, "close_browser")
            _finish(job, acc, True)


# ============================================================
# ENTRYPOINT
# ============================================================

if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "acc1"
    login_tiktok(get_account("tiktok", name))
