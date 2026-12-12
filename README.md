# AutoReel Studio

Ứng dụng Desktop chạy cục bộ trên Windows hỗ trợ quản lý nhiều Facebook Fanpage (Meta Graph API / System User Token), thống kê số liệu, tự động đăng bài, cào & đăng truyện đa CMS (Feji CMS / TTC CMS / TTC Studio) và xử lý kho video media hàng loạt với FFmpeg theo kiến trúc modular.

## Kiến trúc công nghệ

| Lớp | Công nghệ | Thư mục |
|---|---|---|
| **Frontend (Desktop)** | Electron + React + Vite + TypeScript + Tailwind CSS | `frontend/` |
| **Backend (Local API)** | Python 3.10+ + FastAPI + Uvicorn + SQLAlchemy 2.0 + APScheduler | `backend/` |
| **Database** | SQLite (WAL mode) + Alembic migrations | `backend/data/anhtonton.db` |
| **Media Engine** | FFmpeg (local CLI, điều phối bằng worker pool) | Hệ thống (`ffmpeg` trong `PATH`) |

## Yêu cầu môi trường (Windows)

- Node.js >= 20 & npm
- Python >= 3.10
- FFmpeg đã cài và có trong `PATH`

## Cài đặt lần đầu

```powershell
# 1. Cài đặt Backend (Python virtualenv)
python -m venv backend\.venv
backend\.venv\Scripts\pip install -r backend\requirements.txt
Copy-Item backend\.env.example backend\.env

# Tùy chọn trong backend/.env:
# META_REELS_GRAPH_API_VERSION=v27.0 (dùng cho luồng đăng Reels và gắn nhãn AI info `is_ai_generated`)

# 2. Cài đặt Frontend (Electron + React)
npm --prefix frontend install
```

## Chạy môi trường phát triển (Dev)

Mở 2 terminal (hoặc dùng script ở root):

```powershell
# Terminal 1: Chạy Backend FastAPI (http://127.0.0.1:8765, Swagger tại /docs)
npm run dev:backend

# Terminal 2: Chạy Desktop App (Vite + Electron)
npm run dev:frontend
```

## Kiểm chứng cục bộ (Tests, Migration & Build)

```powershell
# 1. Kiểm tra Alembic migration trên DB hiện tại
cd backend; .\.venv\Scripts\alembic upgrade head; cd ..

# 2. Test Backend
npm run test:backend

# 3. Typecheck & Build Frontend + Electron
npm run check:frontend
```

---

## Quy trình sửa code, test và phát hành bản cập nhật (`release/v*`)

> **Không chạy CI/CD trên `main`**: nhánh `main` chỉ dùng để lưu code phát triển và test trực tiếp ở máy bạn (push lên `main` không tốn phút GitHub Actions hay tự tạo file `.exe`). CI/CD chỉ kích hoạt khi tạo và đẩy nhánh phát hành **`release/v*`**.

### Bước 1: Sửa bug / làm tính năng mới & tự test cục bộ
1. Lấy code mới nhất từ `main`, sửa code và tự test trực tiếp trên máy:
   ```powershell
   git checkout main
   git pull origin main
   ```
   *(Có thể tạo nhánh `fix/...` hoặc `feat/...` khi cần tách việc, sau đó merge vào `main`.)*
2. Chạy ứng dụng để test thực tế (`npm run dev:backend` & `npm run dev:frontend`), và kiểm tra nhanh:
   ```powershell
   backend\.venv\Scripts\pytest backend\tests
   npm --prefix frontend run typecheck
   npm --prefix frontend run build
   ```
3. Đẩy code đã test lên `main`:
   ```powershell
   git push origin main
   ```

### Bước 2: Phát hành bản mới để cập nhật cho người dùng (`release/v*`)
Khi mọi thứ trên `main` đã test xong và muốn ra bản cập nhật mới:
1. Tạo nhánh **`release/v<phiên_bản>`** từ `main` và đẩy lên GitHub:
   ```powershell
   git checkout -b release/v1.0.1 main
   git push -u origin release/v1.0.1
   ```
2. GitHub Actions ([.github/workflows/release-windows.yml](./.github/workflows/release-windows.yml)) sẽ **tự động**:
   - Chạy kiểm tra migration (`alembic upgrade head`), test `pytest`, `typecheck`, và build Frontend/Electron.
   - Đóng gói Backend thành `.exe` (PyInstaller) + smoke test `/api/v1/health` và `/api/v1/stories/config`.
   - Build bộ cài đặt Windows **`AutoReel-Studio-Setup-X.Y.Z.exe`**, `.blockmap` và `latest.yml`.
   - Đăng bản **Latest Release** mới lên mục **GitHub Releases** của repo.

### Quy ước đặt tên nhánh `release/v*` & Tự động tính số phiên bản
| Tên nhánh đẩy lên GitHub | Phiên bản tạo ra | Trường hợp dùng |
| :--- | :--- | :--- |
| `release/v1.0.1` | `v1.0.1` | Ra bản vá lỗi cụ thể `1.0.1` |
| `release/v1.1` | `v1.1.0` | Ra phiên bản tính năng mới `1.1.0` |
| Push thêm commit lên `release/v1.1` (đã có `v1.1.0`) | `v1.1.1` | Vá nóng trực tiếp trên nhánh phát hành |
| `release/v2` | `v2.0.0` | Ra phiên bản lớn `2.0.0` |

> **Lưu ý Git**: Không đặt tên nhánh là `release` (không có `/v...`) vì Git sẽ xung đột với các nhánh `release/v*`. Nếu có hotfix trên nhánh `release/v*`, nhớ merge ngược về `main` sau khi phát hành xong.

### Bước 3: Cập nhật trên máy người dùng
- Sau khi workflow trên nhánh `release/v*` chạy xong (~8–10 phút), bản mới đã xuất hiện ở **GitHub Releases**.
- Người dùng đang mở **AutoReel Studio** vào tab **Cài đặt hệ thống** $\rightarrow$ app tự báo có bản mới và hiện nút **Cập nhật** để tải + cài đặt tự động qua `latest.yml` (giữ nguyên toàn bộ cấu hình và dữ liệu người dùng).
- **Tùy chọn build `.exe` cục bộ** (cần có `ffmpeg.exe` & `ffprobe.exe` trong `build-assets/bin/`): `npm run dist:win`.

## Quy trình phát triển

Xem chi tiết quy tắc Git, kiến trúc module và bảo mật tại [AGENTS.md](./AGENTS.md).
