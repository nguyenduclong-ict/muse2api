# Nghiên cứu kỹ thuật: Kiểm tra nguyên nhân tính năng Fetch Quota không hoạt động

- **Ngày thực hiện:** 2026-12-02
- **Phạm vi:** Truy vết đầu-cuối (end-to-end) luồng lấy, lưu trữ, sử dụng và hiển thị quota tài khoản trên `muse2apiv2`, đối chiếu trực tiếp với giao thức live của `muse.ai` và container `muse2apiv2` đang chạy.
- **Trạng thái:** Chỉ nghiên cứu & tổng hợp nguồn sơ cấp; chưa chỉnh sửa mã nguồn ứng dụng.

---

## 1. Tóm tắt điều hành (Executive Summary)

1. **Xác nhận tính năng Fetch Quota đang hỏng hoàn toàn trên hệ thống đang chạy:**
   - Kiểm tra trực tiếp DB đang chạy trong container `muse2apiv2` (`/app/db/muse2apiv2.db`) cho thấy cả 4 tài khoản `enabled=1, status="healthy"` đều đang bị đóng băng ở snapshot cũ từ **2026-11-25** (`checked_at ≈ 1795549176`, cũ 7 ngày).
   - Log của container `muse2apiv2` ghi nhận mọi lượt `POST /admin/accounts/quota` và `POST /admin/accounts/{id}/refresh` đều nhận phản hồi **HTTP `409`** (`26` bytes) từ `muse.ai:443`.
2. **Nguyên nhân gốc (100% đã xác minh trực tiếp): Next.js Server Action ID bị xoay vòng sau đợt deploy của `muse.ai`:**
   - `packages/backend/muse_wss.py:615` hardcode `_QUOTA_NEXT_ACTION_ID = "40e0249eeae158685b6a8d0c3b203f53dd4f2c7d63"` (không đổi từ commit đầu `8f8f55fc` ngày 2026-11-17).
   - Khi gửi `POST https://muse.ai/thread/new` với header `next-action: 40e0249eeae158685b6a8d0c3b203f53dd4f2c7d63`, `muse.ai` trả về **HTTP `409 Conflict`**, header `x-nextjs-action-not-found: 1`, body `Server Action unavailable.`.
   - Quét 1.351 JS chunks xác thực từ `muse.ai` cho thấy Server Action `fetchSubscriptionAction` đã đổi sang ID **`406cd44441421b58cea8309747129141947de9f499`** (trong lazy chunks `/_next/static/immutable/chunks/1u-949npjei8-.js`, `248g6m_-oiem9.js`, `2_sww9_s27a4f.js`, `3c93p469092sl.js`, `3u-uz2tuvawg8.js`, được tham chiếu từ initial chunks `2izue7trdqhrc.js` và `3mni-2yppmp1y.js`).
   - Gọi thử live `POST https://muse.ai/thread/new` với ID mới **`406cd44441421b58cea8309747129141947de9f499`** trả về **HTTP `200 OK`** (`Content-Type: text/x-component`) với schema JSON `subscription` giữ nguyên 100%, tương thích hoàn toàn với parser hiện tại của `fetch_quota_http()`.
3. **Lỗi cùng họ trên Reset Muse:**
   - `packages/backend/muse_wss.py:616` hardcode `_UPDATE_USER_PREFERENCES_NEXT_ACTION_ID = "40076d65709b71539d10a9f0f52656ee03877e4d17"`.
   - Trong bundle live hiện tại của `muse.ai`, `updateUserPreferencesAction` cũng đã xoay vòng sang **`40518ddfdf9b262afd43b4bcfc047a530bf6081ee7`** (nằm trong initial chunk `/_next/static/immutable/chunks/3gvq1wn51klai.js`).
4. **Lỗi che giấu sự cố & các bug phụ trong codebase:**
   - **UI che giấu lỗi:** Nút **Refresh All** ở `OverviewPage.tsx:43-53` và `AccountsPage.tsx:283-297` luôn hiện `toast.success(...)` ngay cả khi `okCount === 0` (`0/4`). Vòng poll nền 5 phút ở `App.tsx:28-43` bỏ qua hoàn toàn `results` chứa `ok: false`. `QuotaBars.tsx` không hiển thị `checked_at`.
   - **`NameError` crash:** `POST /admin/accounts/{account_id}/quota` (`routers/accounts.py:291`) gọi `pool.is_connected(account_id)` khi tài khoản đang `resetting` nhưng biến `pool` chưa từng được khai báo trong hàm.
   - **Thiếu guard `resetting` & ghi đè status:** `POST /admin/accounts/quota` (`routers/accounts.py:120-140`) không bỏ qua tài khoản `resetting` và ghi đè mù `status="healthy", last_error=""` khi thành công.
   - **Không có background polling phía backend & thiếu runtime quota check (`BR-004`):** Quota chỉ được poll khi có tab trình duyệt mở (`App.tsx:29-43`); `wss_pool.py` chưa phát hiện lỗi hết quota lúc chạy WSS RPC.

---

## 2. Phần 1 — Bằng chứng kiểm chứng từ nguồn sơ cấp (`muse.ai` & container `muse2apiv2`)

### 2.1. Danh sách nguồn sơ cấp đã kiểm chứng

| Nguồn sơ cấp | Nội dung kiểm chứng |
| :--- | :--- |
| `docker logs --tail 80 muse2apiv2` | Ghi nhận liên tiếp `https://muse.ai:443 "POST /thread/new HTTP/1.1" 409 26` mỗi lần chạy `POST /admin/accounts/quota` và `POST /admin/accounts/{id}/refresh`. |
| `sqlite3 /app/db/muse2apiv2.db` (read-only) | Kiểm tra 4 tài khoản `enabled=1, status="healthy"`: toàn bộ `quota_json` có `checked_at` quanh `1795549176` (`2026-11-25`). |
| `POST https://muse.ai/thread/new` với `_QUOTA_NEXT_ACTION_ID` cũ | Tái hiện trực tiếp phản hồi HTTP `409 Conflict`, header `x-nextjs-action-not-found: 1`, body `'Server Action unavailable.'`. |
| Crawl 1.351 JS chunks từ `GET /thread/new` & `GET /settings` | Tìm toàn bộ `createServerReference(...)` và kiểm tra mọi `/api/*` được tham chiếu; xác nhận không có REST endpoint công khai nào thay thế cho quota. |
| `POST https://muse.ai/thread/new` với ID mới `406cd44441421b58cea8309747129141947de9f499` | Kiểm chứng live trên tài khoản `acc_907000b1ad20`: trả HTTP `200 OK` (`text/x-component`) kèm đầy đủ dữ liệu `subscription` thực tế ngày `2026-12-02`. |

### 2.2. Bằng chứng tái hiện lỗi `409` trên hệ thống đang chạy

Log thực tế từ container `muse2apiv2`:

```text
2026-12-02 10:57:59,112 [DEBUG] urllib3.connectionpool: Starting new HTTPS connection (1): muse.ai:443
2026-12-02 10:58:00,200 [DEBUG] urllib3.connectionpool: https://muse.ai:443 "POST /thread/new HTTP/1.1" 409 26
2026-12-02 10:58:00,204 [DEBUG] urllib3.connectionpool: https://muse.ai:443 "POST /thread/new HTTP/1.1" 409 26
2026-12-02 10:58:00,234 [DEBUG] urllib3.connectionpool: https://muse.ai:443 "POST /thread/new HTTP/1.1" 409 26
2026-12-02 10:58:00,237 [DEBUG] urllib3.connectionpool: https://muse.ai:443 "POST /thread/new HTTP/1.1" 409 26
INFO:     172.19.0.1:54672 - "POST /admin/accounts/quota HTTP/1.1" 200 OK
```

Kết quả tái hiện trực tiếp request của `fetch_quota_http()` (`next-action: 40e0249eeae158685b6a8d0c3b203f53dd4f2c7d63`):

```text
Status: 409
Content-Type: text/plain
x-nextjs-action-not-found: 1
Body: 'Server Action unavailable.'
```

### 2.3. So sánh dữ liệu đóng băng trong DB với dữ liệu live thực tế

Ví dụ trên tài khoản `acc_907000b1ad20` (`ytbjapangologin2712@gmail.com`):

- **Dữ liệu đóng băng trong `/app/db/muse2apiv2.db` (`checked_at: 1795549176.453393`, cũ 7 ngày):**
  ```json
  {
    "plan": "Muse Free",
    "weekly_pct": 34,
    "weekly_reset": "Weekly limit resets on Nov 29",
    "checked_at": 1795549176.453393,
    "extra_pct": 39,
    "extra_remaining": "39% used (1.2B tokens left)"
  }
  ```

- **Phản hồi live ngày `2026-12-02` khi gọi `fetchSubscriptionAction` mới (`406cd44441421b58cea8309747129141947de9f499`):**
  ```text
  Status: 200
  Content-Type: text/x-component
  0:{"a":"$@1","q":"","i":false}
  1:{"success":true,"subscription":{"subscriptionType":"FREE","tier":{"tierId":"hatch_free","name":"Muse Free","tierCode":"HATCH_FREE","isPaid":false,"rank":0},"usage":{"state":"METERED","percentUsed":100,"resetsAt":1796548085,"quotaStatus":"SUFFICIENT"},"statusSubtitle":"Weekly limit resets on Dec 6","usageRowLabel":"Free plan","usageRowValueLabel":"100% used","usageRowFooter":null,"billingSubtitle":null,"topupBalance":43435976,"topupTotal":80000000,"topupRowLabel":"Additional tokens","topupRowValueLabel":"46% used (1B tokens left)","topupEligible":false,"isEligibleToPurchase":null,"entryPointCtaLabel":"Upgrade","managementActions":{"primaryCta":null,"managementRows":[]},"complimentaryRedeemPage":null,"complimentaryOffer":null,"agreement":null}}
  ```

- **Đối chiếu parser (`muse_wss.py:790-806`):**
  - `tier.name` = `"Muse Free"`
  - `usage.percentUsed` = `100` (`weekly_pct`)
  - `statusSubtitle` = `"Weekly limit resets on Dec 6"` (`weekly_reset`)
  - `round((1 - 43435976 / 80000000) * 100)` = `46` (`extra_pct`, khớp với `"46% used (1B tokens left)"`)
  - Ngoài ra `usage` còn có `resetsAt` (`1796548085`) và `quotaStatus` (`"SUFFICIENT"`).

### 2.4. Bảng đối chiếu Next-Action IDs bị hardcode trong `muse_wss.py`

| Hằng số (`packages/backend/muse_wss.py`) | Action Name (`muse.ai`) | ID cũ (đang hardcode) | ID live mới (2026-12-02) | Vị trí chunk live |
| :--- | :--- | :--- | :--- | :--- |
| `_QUOTA_NEXT_ACTION_ID` (`:615`) | `fetchSubscriptionAction` | `40e0249eeae158685b6a8d0c3b203f53dd4f2c7d63` | `406cd44441421b58cea8309747129141947de9f499` | Lazy chunks (`1u-949npjei8-.js`, `248g6m_-oiem9.js`, `2_sww9_s27a4f.js`, `3c93p469092sl.js`, `3u-uz2tuvawg8.js`), tham chiếu từ initial chunks `2izue7trdqhrc.js` & `3mni-2yppmp1y.js` |
| `_UPDATE_USER_PREFERENCES_NEXT_ACTION_ID` (`:616`) | `updateUserPreferencesAction` | `40076d65709b71539d10a9f0f52656ee03877e4d17` | `40518ddfdf9b262afd43b4bcfc047a530bf6081ee7` | Initial chunk `/_next/static/immutable/chunks/3gvq1wn51klai.js` (có mặt trực tiếp trong HTML `/thread/new` & `/settings`) |

> **Lưu ý:** Trong toàn bộ 1.351 chunks đã quét từ `/thread/new` và `/settings`, không có REST API `/api/*` công khai nào cho thông tin quota/subscription; client `muse.ai` gọi trực tiếp `fetchSubscriptionAction({includeAgreement: true})` (tại chunk `3c93p469092sl.js`). Điều này phù hợp với cảnh báo từng nêu trong `docs/research/muse-reset-and-auto-reset.md:167` về việc hash Next.js Server Action có thể thay đổi khi `muse.ai` deploy bản mới.

---

## 3. Phần 2 — Truy vết kiến trúc & danh sách lỗi phát hiện trong codebase (`muse2apiv2`)

### 3.1. Tầng 1 — Upstream HTTP (`packages/backend/muse_wss.py`)

- **Hardcode Action ID tĩnh (`muse_wss.py:615-616, 756`):**
  - `fetch_quota_http()` (`:749-806`) dùng trực tiếp `_QUOTA_NEXT_ACTION_ID` mà không có cơ chế tự phát hiện lại khi nhận HTTP `409` hoặc header `x-nextjs-action-not-found: 1`.
  - `_UPDATE_USER_PREFERENCES_NEXT_ACTION_ID` (`:616`, dùng tại `:733` trong `sync_vm_selection_best_effort`) chịu cùng rủi ro nhưng hiện chỉ chạy best-effort.
- **Xử lý phản hồi HTTP & RSC (`muse_wss.py:770-788`):**
  - Chỉ tách riêng `401` (`MuseAuthError`); các mã lỗi khác (bao gồm `409`) ném `MuseWSSError(f"Quota check HTTP {r.status_code}")` mà không đọc header `x-nextjs-action-not-found` hay nội dung body.
  - Khi parse RSC lines, chỉ kiểm tra `isinstance(obj, dict) and "subscription" in obj`, không kiểm tra `obj.get("success") is False` hoặc `obj.get("error")` trước khi ném `"Quota payload not found in Next-Action response"`.
  - Không áp dụng `Set-Cookie` từ phản hồi (không giống `renew_session_http`).

### 3.2. Tầng 2 — Admin Router (`packages/backend/routers/accounts.py`)

Có 4 điểm gọi `fetch_quota_http()` trong `routers/accounts.py`:

1. **`POST /admin/accounts/quota` (`refresh_all_quotas`, `:120-140`):**
   - **Thiếu guard `resetting`:** Lọc `[a for a in db.list_accounts() if a["enabled"]]` mà không loại `a.get("status") == "resetting"` hay `pool.is_resetting(aid)`.
   - **Ghi đè `status` mù quáng (`:131`):** Gọi `db.update_account(aid, quota_json=json.dumps(q), status="healthy", last_error="")` — nếu chạy trùng lúc tài khoản đang `resetting` hoặc `cooldown`, sẽ ghi đè trạng thái thành `"healthy"`.
   - **Không xử lý `MuseAuthError` (401):** Khi cookie hết hạn (`401`), không gọi `keepalive.reauth_account()` và không chuyển tài khoản sang `status="expired"`.
   - **Không ghi log:** `routers/accounts.py` không import `logging`; mọi exception được nhét vào `{"account_id": aid, "ok": False, "error": str(exc)}` và trả HTTP `200 OK`.

2. **`POST /admin/accounts/{account_id}/quota` (`check_quota`, `:279-300`):**
   - **Bug crash `NameError` (`:291`):**
     ```python
     if acc.get("status") == "resetting":
         return {
             ...
             "account": _serialize_account(acc, pool.is_connected(account_id)),  # NameError: pool chưa được định nghĩa
         }
     ```
     Biến `pool` (`request.app.state.wss_pool`) không được khởi tạo trong `check_quota()`.
   - Có cùng lỗi ghi đè `status="healthy"` (`:297`) và không xử lý `MuseAuthError` (401).

3. **`POST /admin/accounts` (`create_account`, `:183-191`):**
   - Sau `pool.test_account(aid)`, gọi `fetch_quota_http()` trong khối `except Exception: pass` — nuốt hoàn toàn lỗi nếu fetch quota thất bại lúc import.

4. **`POST /admin/accounts/{account_id}/refresh` & `POST /admin/accounts/refresh` (`_refresh_account_full`, `:303-374`):**
   - Dòng `312` kiểm tra `acc.get("status") == "resetting"` nhưng chưa kiểm tra `pool.is_resetting(account_id)`.
   - Dòng `340-358`: Khi `fetch_quota_http()` lỗi, giữ nguyên `quota_json` cũ, đặt `ok = False` và `error = quota_err`, trả HTTP `200 OK`, trong khi DB vẫn giữ `status="healthy", last_error=""`.

### 3.3. Tầng 3 — Database, WSSPool, KeepAliveService & ResetService

- **Database (`packages/backend/db.py:589, 904-922`):**
  - Cột `quota_json TEXT DEFAULT '{}'` nằm trong `allowed` của `update_account()`. Không có đoạn code nào trong `db.py` xóa hoặc ghi đè nhầm `quota_json` khi edit, keepalive, reset hay re-login.
- **Không có background quota polling phía backend:**
  - `WSSPool.maintain_tunnels()` (`packages/backend/services/wss_pool.py:437-471`) chỉ kiểm tra `/health` qua WSS mỗi 60s.
  - `KeepAliveService.run_due()` (`packages/backend/services/keepalive.py:71-84`) chỉ gọi `renew_session_http()` và `check_auth_session_http()`.
  - Do đó, tự động cập nhật quota phụ thuộc hoàn toàn vào vòng `setInterval` 5 phút ở frontend (`App.tsx:29-43`) — nếu không mở trình duyệt thì `quota_json` không bao giờ tự cập nhật.
- **Chênh lệch với Spec `BR-004` (`docs/03_features/01_accounts_and_keepalive/spec.md:57` & `docs/04_tasks/008_git_docker_quota_skip/plan.md:18`):**
  - `WSSPool.is_quota_exhausted()` (`wss_pool.py:60-80`) kiểm tra đúng quy tắc (`weekly_pct >= 100` và không còn `extra_pct < 100`).
  - Tuy nhiên, `execute_chat` (`:539-555`), `stream_chat_events` (`:621-637`) và `generate_media` (`:727-743`) **chưa** bắt lỗi hết quota từ upstream để tự cập nhật `quota_json` (`weekly_pct: 100`) như `BR-004` mô tả.
- **Hệ quả gián tiếp lên `WSSPool` & `ResetService` (`services/reset_service.py:337`):**
  - Vì `quota_json` đóng băng ở dữ liệu cũ (ví dụ `acc_907000b1ad20` lưu `weekly_pct: 34` dù thực tế đã `100`), các bộ lọc dựa trên `is_quota_exhausted()` trong `WSSPool` và `ResetService` đang dùng dữ liệu lỗi thời.

### 3.4. Tầng 4 — Frontend UI (`packages/frontend/src/`)

- **`App.tsx:28-43`:**
  - `setInterval` gọi `POST /admin/accounts/quota` mỗi 5 phút (không chạy ngay lúc mount), bỏ qua hoàn toàn mảng `results` trả về nên mọi lỗi `ok: false` đều bị nuốt im lặng.
- **`OverviewPage.tsx:43-53` & `AccountsPage.tsx:283-297` (Che giấu lỗi):**
  - Nút **Refresh All** ở cả 2 trang nhận HTTP `200` từ `/admin/accounts/quota` hoặc `/admin/accounts/refresh` và **luôn gọi `toast.success(...)`** ngay cả khi `okCount === 0` (ví dụ `"Refreshed quota for 0/4 enabled accounts."`), không đọc trường `error` trong `results`.
  - Ngược lại, nút **Refresh** từng dòng ở `AccountsPage.tsx:263-281` có kiểm tra `if (res.ok)` và hiện `toast.error("Refresh completed with issue: Quota check HTTP 409")` khi thất bại.
- **`QuotaBars.tsx:3-88`:**
  - Kiểu `QuotaInfo` (`plan`, `weekly_pct`, `extra_pct`, `extra_remaining`, `weekly_reset`, `checked_at`) khớp 1:1 với payload backend (không có lệch tên trường).
  - Không hiển thị `checked_at` (kể cả trong tooltip), khiến người dùng khó nhận biết dữ liệu quota đã cũ nhiều ngày.
  - Edge case tại `:37-86`: nếu `quota.plan` có giá trị nhưng `weekly_pct` và `extra_pct` đều thiếu/`null`, điều kiện dòng `37` đi qua và render một `<div>` rỗng.

### 3.5. Tầng 5 — Coverage kiểm thử (`packages/backend/tests/`)

- Hiện **chưa có test nào** cho `fetch_quota_http()`, `POST /admin/accounts/quota`, `POST /admin/accounts/{id}/quota`, hay xử lý HTTP `409` / `x-nextjs-action-not-found`.
- `test_one_tap_relogin.py:470` mock bỏ qua `routers.accounts.fetch_quota_http`.
- `test_account_supported_models.py:333`, `test_muse_reset_and_auto_reset.py:269` và `test_reset_guard_and_request_wait.py:310` chỉ test hàm `is_quota_exhausted()` với `quota_json` tự tạo.

---

## 4. Phần 3 — Đề xuất hướng khắc phục

### P0 — Khôi phục tính năng & chống gãy khi `muse.ai` redeploy
1. **Cập nhật ID mới ngay lập tức trong `packages/backend/muse_wss.py:615-616`:**
   - `_QUOTA_NEXT_ACTION_ID = "406cd44441421b58cea8309747129141947de9f499"`
   - `_UPDATE_USER_PREFERENCES_NEXT_ACTION_ID = "40518ddfdf9b262afd43b4bcfc047a530bf6081ee7"`
2. **Thêm cơ chế tự khám phá + cache in-memory Next-Action ID** (dùng `threading.Lock` tránh nhiều thread cùng crawl):
   - Khi gọi Next-Action gặp HTTP `409` hoặc header `x-nextjs-action-not-found: 1`, tự tải `GET /thread/new` (hoặc `/settings`), trích danh sách initial JS chunks, tìm `createServerReference("<40-42 hex>", ..., "<ActionName>")` (duyệt tối đa 2 tầng: initial chunks → lazy chunks được tham chiếu), cập nhật cache trong RAM và retry lại 1 lần.

### P1 — Sửa các bug logic & che giấu lỗi
1. **Sửa `NameError` tại `packages/backend/routers/accounts.py:279-292`:** Khai báo `pool = request.app.state.wss_pool` trong `check_quota()`.
2. **Bảo vệ trạng thái tài khoản trong `refresh_all_quotas()` (`routers/accounts.py:120-140`) và `check_quota()` (`:279-300`):**
   - Bỏ qua tài khoản đang reset (`acc.get("status") == "resetting" or pool.is_resetting(aid)`).
   - Chỉ cập nhật `quota_json` (không ghi đè mù `status="healthy"` nếu tài khoản đang ở trạng thái khác); xử lý `MuseAuthError` (401 → One-Tap hoặc `expired`) và ghi log lỗi rõ ràng.
3. **Sửa Toast ở Frontend (`OverviewPage.tsx:46-51`, `AccountsPage.tsx:288-295`):**
   - Khi `okCount === 0` (và có tài khoản kiểm tra), hiển thị `toast.error` kèm thông báo lỗi đầu tiên thay vì `toast.success`.
   - Khi thành công một phần (`0 < okCount < total`), hiển thị cảnh báo rõ số tài khoản lỗi.
4. **Cải thiện `QuotaBars.tsx`:** Hiển thị `checked_at` (ít nhất qua `title` tooltip hoặc dòng thời gian gọn) và xử lý edge case khi chỉ có `plan`.

### P2 — Kiến trúc dài hạn & Kiểm thử
1. Cân nhắc bổ sung lịch chạy nền fetch quota định kỳ phía backend (không phụ thuộc tab trình duyệt mở).
2. Rà soát và hoàn thiện cơ chế phát hiện hết quota lúc runtime theo `BR-004` trong `wss_pool.py`.
3. Thêm unit/integration tests cho `fetch_quota_http()` (`200`, `401`, `409` + auto-rediscovery, payload lỗi), `POST /admin/accounts/quota` và `POST /admin/accounts/{id}/quota` (bao gồm case `resetting`).
