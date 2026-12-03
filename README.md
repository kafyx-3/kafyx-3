# kafyx-3

Simple no-scroll Python portfolio (WSGI-ready untuk lokal, Render, maupun PythonAnywhere).

## Jalankan Lokal

```bash
python3 app.py
```

Buka `http://localhost:8000`.

## Deploy di Render (Support Custom Domain Gratis)

1. Buka [Render Dashboard](https://dashboard.render.com) -> **New +** -> **Web Service**.
2. Pilih repo `kafyx-3/kafyx-3`.
3. Isi konfigurasi (atau otomatis terbaca dari `render.yaml`):
   - **Runtime**: `Python 3`
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `gunicorn app:application --bind 0.0.0.0:$PORT`
   - **Instance Type**: `Free`
4. Klik **Deploy Web Service**.
5. Setelah live, masuk tab **Settings -> Custom Domains -> Add Custom Domain**, masukkan domain kamu, lalu masukkan DNS record dari Render ke panel DNS kamu (tanpa `https://` dan tanpa `/` di akhir).

Edit nama, role, atau link GitHub di `PROFILE` dalam `app.py`.
