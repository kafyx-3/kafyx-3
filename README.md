# kafyx-3

Simple no-scroll Python portfolio (WSGI-ready untuk lokal, Vercel, Render, maupun PythonAnywhere).

## Jalankan Lokal

```bash
python3 app.py
```

Buka `http://localhost:8000`.

## Deploy di Vercel (Gratis, Tanpa CC, Support Custom Domain)

1. Login ke [vercel.com](https://vercel.com) pakai GitHub -> **Add New... -> Project**.
2. Import repo `kafyx-3/kafyx-3` -> langsung klik **Deploy** (tidak perlu ubah setting apa pun).
3. Untuk **Custom Domain**: masuk ke project -> **Settings -> Domains -> Add** -> masukkan domain kamu -> salin DNS record dari Vercel ke panel DNS kamu (tanpa `https://` dan tanpa `/` di belakang).

Edit nama, role, atau link GitHub di `PROFILE` dalam `app.py`.
