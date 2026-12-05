# AGENTS.md — Hướng dẫn làm việc cho AI Agent (Anhtonton Studio)

Tài liệu này quy định kiến trúc, quy trình Git, chuẩn code, bảo mật và tiêu chí hoàn thành (Definition of Done) cho mọi phiên làm việc trên repository **Anhtonton Studio**.

---

## 1. Tổng quan dự án & Kiến trúc

**Anhtonton Studio** là ứng dụng Desktop chạy cục bộ trên Windows, thiết kế theo kiến trúc modular (mỗi tính năng là một module độc lập) cho quản lý nhiều Facebook Fanpage và xử lý media hàng loạt:

- **Frontend (`frontend/`)**: Electron + React + Vite + TypeScript + Tailwind CSS.
  - Chịu trách nhiệm giao diện Desktop, chọn thư mục local, System Tray, và giao tiếp với Backend qua REST API / WebSocket cục bộ (`http://127.0.0.1:8765`).
- **Backend (`backend/`)**: Python 3.10+ + FastAPI + Uvicorn + SQLAlchemy 2.0 + SQLite (WAL mode) + Alembic + APScheduler + FFmpeg.
  - Chịu trách nhiệm gọi Meta Graph API (System User Token), lưu trữ dữ liệu cục bộ, lập lịch đăng bài/đồng bộ thống kê, và điều phối worker xử lý video (FFmpeg) có giới hạn luồng song song.

### Phạm vi & Tuân thủ
- Chỉ tích hợp các luồng hợp lệ: Meta Graph API chính thức (System User Token), phân tích số liệu Fanpage, quản lý kho nội dung và biên tập video cho nội dung do người dùng sở hữu hoặc được cấp phép.
- Không xây dựng cơ chế vượt rào kiểm duyệt bản quyền hoặc thu thập dữ liệu trái phép từ nguồn có bản quyền.

---

## 2. Quy trình Git & Phát hành 2 kênh (`main` Dev / `release` Production)

1. **Không bao giờ sửa code hoặc commit trực tiếp lên `main` hoặc `release`**.
2. **Không bao giờ tự ý tạo nhánh mới**: trước khi bắt đầu sửa code, Agent phải **đề xuất tạo nhánh mới** (nêu rõ tên nhánh gợi ý) hoặc **đề xuất code tiếp vào nhánh đã có** và **chờ người dùng xác nhận** rồi mới thực hiện `git checkout` / `git checkout -b`.
3. **Lưu ý quy ước đặt tên nhánh**:
   - Tạo nhánh làm việc từ `main`: `git checkout main && git pull origin main`
     - `feat/<ten-tinh-nang>` — tính năng mới (VD: `feat/fb-pages-auth`, `feat/fanpage-analytics`).
     - `fix/<mo-ta-ngan>` — sửa lỗi.
     - `chore/<mo-ta-ngan>` — cấu hình, nâng cấp thư viện, tài liệu.
   - **Cấm tạo nhánh dạng `release/...`** vì xung đột tên ref với nhánh `release` cố định.
4. **Commit message** dùng **Conventional Commits**:
   - `feat(facebook): add encrypted system user token storage`
   - `fix(media): clamp ffmpeg concurrency limit on windows`
   - `chore(init): scaffold electron frontend and fastapi backend`
5. **Luồng Push, Build Dev & Phát hành Release**:
   - Chỉ push nhánh lên `origin` khi tất cả kiểm chứng (Alembic, `pytest`, `typecheck`, `build`) đã đạt.
   - Chỉ merge nhánh vào `main` sau khi người dùng review và xác nhận:
     - **Push/merge vào `main`**: CI/CD tự động build bản **Dev** (`AutoReel Studio Dev`, tag `vX.Y.Z-dev.N`, manifest `dev.yml`, chế độ `--prerelease`) để test trước (hỗ trợ nút Update riêng cho kênh `dev`).
   - Chỉ merge `main` sang `release` khi người dùng báo đã test bản Dev OK và yêu cầu phát hành cho người dùng:
     - **Push/merge `main` $\rightarrow$ `release`**: CI/CD tự động build bản **Release chính thức** (`AutoReel Studio`, tag `vX.Y.Z`, manifest `latest.yml`, chế độ `--latest`) để cập nhật cho toàn bộ người dùng.

---

## 3. Cấu trúc Modular (Frontend & Backend tách biệt)

### Backend (`backend/app/`)
- `core/`: Hạ tầng dùng chung (`config.py`, `database.py`, `security.py`, job queue, logging).
- `modules/<feature>/`: Mỗi tính năng là 1 package độc lập gồm:
  - `models.py` — SQLAlchemy ORM models (nhớ import vào `alembic/env.py` để tạo migration).
  - `schemas.py` — Pydantic request/response models.
  - `service.py` — Business logic (không đặt logic phức tạp trong router).
  - `router.py` — FastAPI `APIRouter`, đăng ký tại `app/main.py` với prefix `/api/v1/<feature>`.
- `tests/`: Unit & API tests theo từng module (`test_<feature>.py`).

### Frontend (`frontend/`)
- `electron/`: Electron main process (`main.ts`), `preload.ts` (contextIsolation = true, không bật `nodeIntegration`).
- `src/app/`: Shell layout, sidebar, navigation, providers.
- `src/shared/`: API client, common UI components, types dùng chung.
- `src/features/<feature>/`: Mỗi tính năng là 1 thư mục độc lập (`api.ts`, `types.ts`, `components/`, `index.tsx`) khớp với module tương ứng ở Backend.

### Quy tắc mở đường dẫn (In-App Chromium Window)
- **Bắt buộc**: Mọi tính năng cần mở link web (`http://` / `https://`) phải mở trực tiếp **trong ứng dụng bằng cửa sổ Chromium nhỏ của Electron** thông qua `window.desktopApi.openInAppBrowser(url, { title, width, height })` — **không mở bằng trình duyệt ngoài của hệ điều hành** (`shell.openExternal`).
- Các link `<a target="_blank">` trong UI cũng được `mainWindow.webContents.setWindowOpenHandler` chặn và chuyển hướng mở bằng cửa sổ Chromium nhỏ trong app.
- Cửa sổ popup nội bộ phải giữ nguyên thiết lập an toàn (`contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`, dùng `partition: "persist:in-app-browser"`).

### Quy tắc đồng bộ Contract
- Mọi endpoint mới phải dùng prefix `/api/v1/...` và có Pydantic schema rõ ràng ở Backend + TypeScript interface tương ứng ở Frontend.
- Mọi tác vụ chạy lâu (đồng bộ nhiều Fanpage, đăng hàng loạt, render video) phải chạy bất đồng bộ (background job) và trả về trạng thái/tiến độ, không block request HTTP.

---

## 4. Bảo mật & Dữ liệu cục bộ

- **Cấm tuyệt đối** commit file `.env`, file cơ sở dữ liệu (`*.db`, `*.db-wal`, `*.db-shm`), Facebook Token thật, mật khẩu, hoặc file video dung lượng lớn.
- Ứng dụng dùng cá nhân trên nhiều máy Windows (đồng bộ qua thư mục Google Drive cục bộ): Token Facebook / BM / CMS được lưu trực tiếp dạng plaintext trong SQLite cục bộ và file đồng bộ cá nhân qua `backend/app/core/security.py` (không khóa theo Windows Keyring từng máy).
- Vẫn luôn ẩn (mask) token trong log và API response (dùng `mask_secret()`).
- Khi cần thêm biến môi trường mới, luôn cập nhật `backend/.env.example` và `README.md`.

---

## 5. Quy trình thực hiện mỗi tính năng

Khi người dùng yêu cầu tính năng mới, Agent thực hiện theo thứ tự:
1. Kiểm tra nhánh Git hiện tại (đảm bảo đang ở nhánh `feat/...` phù hợp, không ở `main`).
2. Đề xuất thiết kế ngắn gọn (DB schema, API endpoints, giao diện, edge cases) nếu yêu cầu còn điểm mở.
3. Triển khai theo cấu trúc modular (`backend/app/modules/<feature>` + `frontend/src/features/<feature>`).
4. Tạo Alembic migration nếu có thay đổi bảng DB.
5. Chạy đầy đủ bộ kiểm chứng ở Mục 6.
6. Tóm tắt ngắn gọn thay đổi, hướng dẫn cách test thủ công trên Windows, và hỏi xác nhận trước khi push/merge vào `main`.

---

## 6. Tiêu chí hoàn thành (Definition of Done)

Trước khi báo hoàn thành hoặc commit, bắt buộc chạy và pass toàn bộ lệnh sau:

```powershell
# 1. Kiểm chứng Backend
backend\.venv\Scripts\pytest backend\tests

# 2. Kiểm chứng Frontend (TypeScript + Vite + Electron build)
npm --prefix frontend run typecheck
npm --prefix frontend run build
```

Nếu thay đổi schema DB, kiểm tra thêm migration:
```powershell
cd backend; .\.venv\Scripts\alembic upgrade head
```
