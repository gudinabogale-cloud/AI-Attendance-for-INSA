# AI Face-Recognition Attendance System
**JIT — Jimma Institute of Technology · ECE Department**

Real-time face recognition attendance system using a pre-trained dlib ResNet-34 model.
Two roles: **Admin** (full access) and **Student/Employee** (own data only).

---

## AI Model

| Item | Detail |
|---|---|
| Architecture | dlib ResNet-34 |
| Output | 128-dimensional face embedding vector |
| Benchmark accuracy | **99.38%** on Labeled Faces in the Wild (LFW) |
| This project accuracy | **98.33%** (leave-one-out CV, 60 samples, 17 people) |
| Detection | HOG + SVM (CPU real-time, no GPU needed) |
| Matching | Euclidean distance — threshold ≤ 0.50 |

## Dataset

| Source | People | Images | License |
|---|---|---|---|
| Labeled Faces in the Wild (LFW) — UMass Amherst | 6 | 90 | Research/non-commercial |
| Ethiopian public figures — Wikimedia Commons | 10 | ~200 | CC license |
| Personal capture (Gudina Bogale) | 1 | 21 | Personal |

LFW homepage: http://vis-www.cs.umass.edu/lfw/

---

## Requirements

- Python 3.8 or higher
- Webcam (USB or built-in)
- Windows 10/11 (or Linux/macOS — camera index may differ)

---

## Setup — Step by Step

### Step 1 — Install dependencies

```powershell
pip install -r backend\requirements.txt
```

> If `dlib` fails to build: `pip install dlib-bin` then `pip install face-recognition --no-deps`

### Step 2 — Run the application

```powershell
python backend\app.py
```

You will see:
```
[AI]  Loaded 303 encodings for 17 people
[SRV] http://localhost:5000
```

### Step 3 — Open the browser

Go to: **http://localhost:5000**

### Step 4 — Admin login

| Field | Value |
|---|---|
| Username | `admin` |
| Password | `admin123` |

Click **Admin** tab on the login page, enter credentials.

### Step 5 — Register students (Admin)

1. Click the **Users** icon (👥) in the top nav
2. Click **Register** button
3. Enter student name, roll number, and role
4. The system will capture 20 face samples from the live camera — student must look at the camera

### Step 6 — Students take attendance

1. Student opens **http://localhost:5000**
2. Clicks **Student / Employee** tab
3. Enters their **Full Name** and **Roll Number**
4. Clicks **Login**
5. Clicks **📷 Take My Attendance**
6. Looks at the camera — after 3 consecutive recognitions, attendance is marked automatically

---

## Default Credentials

| Role | Field | Value |
|---|---|---|
| Admin | Username | `admin` |
| Admin | Password | `admin123` |
| Student | Name | their registered name |
| Student | Roll | their roll number |

Change the admin password in **Settings** (⚙️ icon) after first login.

---

## What Each Role Can See

### Student / Employee
- 📷 **Camera** — take their own attendance (face recognition)
- 📊 **My Attendance** — present/absent days calendar, attendance rate, detailed records
- 👤 **My Profile** — their own name, roll, role, photo count

### Admin
- 🏠 **Dashboard** — total students, present/absent today, days recorded, live recognition
- 🎥 **Live Camera** — real-time face recognition feed with all recognitions
- 👥 **Users** — register new users, recapture faces, delete users
- 📋 **Reports** — all attendance records, filter by date and name, export CSV
- ⚙️ **Settings** — change admin password, view system status

---

## File Structure

```
AI-Attendance-INSA/
├── run.ps1                        ← one-command launch
├── README.md
├── backend/
│   ├── app.py                     ← Flask server (all logic)
│   ├── requirements.txt
│   ├── users.json                 ← registered users
│   ├── admin.json                 ← admin credentials (hashed)
│   ├── secret.key                 ← Flask session key
│   ├── dataset/<Name>/*.jpg       ← face images per person
│   ├── trainer/
│   │   └── encodings.npy          ← pre-trained face embeddings
│   ├── attendance/
│   │   └── attendance_YYYY-MM-DD.csv
│   └── templates/
│       └── index.html             ← full single-page UI
```

---

## CSV Report Format

File: `backend/attendance/attendance_YYYY-MM-DD.csv`

| Column | Example |
|---|---|
| Name | Gudina Bogale |
| Roll | INS-001 |
| Date | 2024-01-15 |
| Time | 09:23:11 |

Export all records via **Reports → Export CSV** (admin only).
