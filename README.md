# Anhtonton Studio

Ứng dụng Desktop chạy cục bộ trên Windows hỗ trợ quản lý nhiều Facebook Fanpage (Meta Graph API / System User Token), thống kê số liệu, tự động đăng bài và xử lý kho media nội bộ theo kiến trúc modular.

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

## Kiểm chứng (Tests & Build)

```powershell
# Test Backend
npm run test:backend

# Typecheck & Build Frontend + Electron
npm run check:frontend
```

## Quy trình phát triển

Xem chi tiết quy tắc Git feature-branch, kiến trúc module và bảo mật tại [AGENTS.md](./AGENTS.md).

### Lộ trình nhánh tính năng
1. `feat/project-init` — Khởi tạo khung monorepo (Electron + React + FastAPI + SQLite + Health Check + `AGENTS.md`).
2. `feat/fb-pages-auth` — Quản lý System User Token (mã hóa local) & đồng bộ danh sách Fanpage.
3. `feat/fanpage-analytics` — Thu thập & thống kê số liệu các Fanpage.
4. `feat/auto-post` — Tự động đăng bài & lập lịch đăng nhiều Fanpage.
5. `feat/media-studio` — Quản lý kho nội dung & xử lý video hàng loạt với FFmpeg.
