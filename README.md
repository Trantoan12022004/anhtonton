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

## Quy trình sửa code, build bản Dev (`main`) và phát hành bản Release (`release`)

Hệ thống CI/CD ([.github/workflows/release-windows.yml](./.github/workflows/release-windows.yml)) hỗ trợ **2 kênh ứng dụng độc lập** cài song song được trên cùng một máy Windows và đều có **nút kiểm tra & tự động cập nhật (Auto-Updater)** trong tab **Cài đặt hệ thống**:

| Kênh | Nhánh Git | Tên App & `appId` | File cài đặt & Manifest | Đối tượng sử dụng |
| :--- | :--- | :--- | :--- | :--- |
| **Bản Dev** | `main` | `AutoReel Studio Dev` (`com.anhtonton.studio.dev`) | `AutoReel-Studio-Dev-Setup-X.Y.Z-dev.N.exe` + `dev.yml` | Dev/QA test trực tiếp trước khi phát hành |
| **Bản Release** | `release` | `AutoReel Studio` (`com.anhtonton.studio`) | `AutoReel-Studio-Setup-X.Y.Z.exe` + `latest.yml` | Bản chính thức cho toàn bộ người dùng |

> **Lưu ý Git**: Không tạo nhánh con dạng `release/...` (VD `release/v1.1`) vì sẽ xung đột tên ref với nhánh `release` cố định. Hãy dùng tên nhánh `feat/...`, `fix/...`, hoặc `chore/...`.

### Bước 1: Sửa bug / làm tính năng mới & test cục bộ
1. Đồng bộ code mới nhất từ `main` và làm việc trên nhánh riêng (hoặc trực tiếp nếu sửa nhanh theo quy trình repo):
   ```powershell
   git checkout main
   git pull origin main
   git checkout -b fix/ten-loi-hoac-feat
   ```
2. Sửa code, chạy dev server để test thực tế (`npm run dev:backend` & `npm run dev:frontend`).
3. Chạy đầy đủ bộ kiểm chứng trước khi đưa lên `main`:
   ```powershell
   backend\.venv\Scripts\pytest backend\tests
   npm --prefix frontend run typecheck
   npm --prefix frontend run build
   ```

### Bước 2: Đẩy code lên `main` $\rightarrow$ Tự động ra file `.exe` bản Dev để test
Khi code đã ổn, merge vào `main` và push lên GitHub:
```powershell
git checkout main
git pull origin main
git merge --no-ff fix/ten-loi-hoac-feat
git push origin main
```
- GitHub Actions sẽ tự động chạy test + build và đăng bản **Pre-release** mới dạng `v1.0.1-dev.1`, `v1.0.1-dev.2`... tại mục **Releases**.
- **Cài đặt lần đầu**: tải `AutoReel-Studio-Dev-Setup-*.exe` từ GitHub Releases về cài (chạy song song với bản chính thức, thư mục dữ liệu Windows tách riêng tại `%APPDATA%\AutoReel Studio Dev`).
- **Các lần sau**: mở app **AutoReel Studio Dev** $\rightarrow$ vào tab **Cài đặt hệ thống** $\rightarrow$ bấm **Kiểm tra cập nhật** $\rightarrow$ **Cập nhật ngay** để app tự tải bản Dev mới nhất mà không cần tải tay.

### Bước 3: Test Dev đạt $\rightarrow$ Đẩy `main` lên `release` để cập nhật bản mới nhất cho người dùng
Sau khi test bản Dev trên Windows hoạt động ổn định, hợp nhất `main` vào nhánh `release` và đẩy lên GitHub:
```powershell
git checkout release
git pull origin release
git merge --no-ff main -m "release: publish next stable version"
git push origin release
```
- GitHub Actions sẽ tự động tính số phiên bản ổn định tiếp theo (`v1.0.1`, `v1.0.2`...), build `AutoReel-Studio-Setup-X.Y.Z.exe` + `latest.yml`, và phát hành bản chính thức (**Latest**) lên GitHub Releases.
- Người dùng đang mở **AutoReel Studio** (bản chính thức) sẽ tự động nhận thông báo cập nhật qua nút **Cập nhật** trong tab **Cài đặt hệ thống** (và dữ liệu người dùng tại `%APPDATA%\AutoReel Studio` được giữ nguyên).

### Bước 4: Tùy chọn tăng phiên bản lớn (`minor` / `major`) hoặc đóng gói cục bộ
- **Phát hành bản `minor` (`v1.1.0`) hoặc `major` (`v2.0.0`)**: trên GitHub $\rightarrow$ tab **Actions** $\rightarrow$ chọn **Build & Release Windows Installer** $\rightarrow$ bấm **Run workflow**:
  - `Use workflow from`: chọn nhánh **`release`** (hoặc `main` nếu build Dev)
  - `channel`: `auto` (hoặc chọn rõ `release` / `dev`)
  - `bump_type`: chọn **`minor`** (tăng `0.X.0`) hoặc **`major`** (tăng `X.0.0`)
  - `explicit_version`: hoặc nhập thẳng số phiên bản mong muốn (VD `1.1.0`)
  - `release_mode`: `auto` (hoặc `draft` nếu muốn tạo bản nháp kiểm tra trước)
- **Đóng gói `.exe` thủ công trên máy Windows** (cần có `ffmpeg.exe` & `ffprobe.exe` trong `build-assets/bin/`):
  ```powershell
  npm run dist:win
  ```

## Quy trình phát triển

Xem chi tiết quy tắc Git, kiến trúc module và bảo mật tại [AGENTS.md](./AGENTS.md).
