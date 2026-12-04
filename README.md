# SmartCanteen – Smart Food Pre-Ordering & Canteen Management System

> **Tagline:** Order Smart • Skip the Queue • Eat Happy!  
> **Motto:** *"Don't Waste Time in Queues. Order Before You Reach the Canteen!"*  
> **Institution:** BONAM VENKATA CHALAMAYYA ENGINEERING COLLEGE (BVC), ODALAREVU

---

## Project Overview

SmartCanteen is a full-stack web application built with **Python Flask**, **SQLite**, **HTML5/CSS3/JavaScript**, **QR Code generation**, and **Chart.js** to eliminate lunch-hour crowding at the BVC Engineering College canteen.

Students browse the menu, add dishes to their cart, schedule a pickup time slot from their classroom, and pay via **UPI QR (manually confirmed by staff)** or **Cash at Canteen** — **with zero student login or registration required**.

---

## Key Features

### Student Portal (Zero Login Required)
- **Homepage (`/`)**: SmartCanteen branding, BVC Engineering College header, live pickup slot capacities, Today's Specials, Popular Food Items, 9 Categories, How It Works, About & Contact info.
- **Food Menu (`/menu`)**: 9 categories (*Breakfast, Veg Meals, Non-Veg Meals, Biryani, Rice Items, Snacks, Fast Food, Beverages, Desserts*), live search, Veg/Non-Veg filter, Availability badges (*Available, Sold Out, Temporarily Unavailable*), and price/prep-time sorting.
- **Shopping Cart (`/cart`)**: Quantity steppers, item-wise totals, optional classmate labels for group orders, live bill calculation.
- **Scheduled Checkout (`/checkout`)**: Collects essential classroom details (Name, Roll Number, Department, Class/Section, Phone), optional **Classroom Group Ordering**, capacity-controlled pickup slots (auto-disables full slots & suggests alternatives), and **manual UPI QR payment** or **Cash on Pickup**.
- **Real-Time Order Tracking (`/order-tracking`)**: Auto-polls every 4 seconds, 6-step status timeline, **Digital Order Token** (`BVC-101`), scannable **QR Pickup Pass**, **Browser + In-App Notifications**, rule-based cancellation (allowed only before `Preparing`), and post-collection **Feedback & Star Ratings**.

### Canteen Owner Dashboard (`/owner`)
- Secure staff login (`staff_accounts` table with hashed passwords).
- Real-time KPI overview & prominent **New Orders Spotlight**.
- One-click workflow transitions: **Accept Order**, **Reject Order**, **Start Preparing**, **Mark as Ready**, **Confirm Pickup**, and staff confirmation of **UPI/Cash payments** after receipt is checked.
- **QR Code Pickup Verification** (webcam `BarcodeDetector` scan or manual token/Order ID input).
- Full **Food Menu CRUD** + quick availability toggles and **Pickup Slot Capacity Management**.

### Admin Dashboard (`/admin`)
- Secure admin login (`admin_accounts` table).
- **Chart.js Analytics**: Daily sales & order volume, category revenue doughnut, time-slot food demand insights, top-selling dishes.
- **Sales Reports** (Daily / Weekly / Monthly + CSV Export), **Payment Reports**, **Category Management**, **Staff Account Management**, **Student Feedback**, and **System Settings**.

---

## Project Structure

```text
canteen/
├── app.py                     # Flask app entry point
├── database.py                # SQLite schema (11 tables) & realistic sample seed data
├── utils.py                   # Auth decorators, QR generation, slot capacity helpers
├── requirements.txt           # Python dependencies
├── README.md                  # Documentation & setup guide
├── database/
│   └── smartcanteen.db        # Auto-created locally; excluded from Git
├── routes/
│   ├── student_routes.py      # Student pages & public/order APIs
│   ├── payment_routes.py      # UPI QR display; staff-confirmed transfers
│   ├── owner_routes.py        # Owner/Kitchen auth, order workflow, QR, menu & slots
│   └── admin_routes.py        # Admin auth, analytics, reports, categories, staff, settings
├── templates/
│   ├── base.html
│   ├── index.html
│   ├── menu.html
│   ├── cart.html
│   ├── checkout.html
│   ├── order_tracking.html
│   ├── owner_dashboard.html
│   └── admin_dashboard.html
├── static/
│   ├── css/style.css          # Dark Navy • Electric Blue • Cyan Glow Glassmorphism theme
│   ├── js/
│   │   ├── main.js
│   │   ├── cart.js
│   │   ├── checkout.js
│   │   ├── tracking.js
│   │   ├── owner.js
│   │   └── admin.js
│   └── images/
│       ├── logo.svg
│       ├── hero_canteen.png
│       └── food/*.png
└── tests/
    └── test_smartcanteen.py   # Full-stack integration test suite
```

---

## Installation & Running in VS Code

### 1. Open Project in VS Code
Open the project folder `canteen` in VS Code and launch the integrated terminal (`Ctrl + ~`).

### 2. Create & Activate Virtual Environment (Recommended)
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

*(On macOS/Linux: `python3 -m venv venv && source venv/bin/activate`)*

### 3. Install Dependencies
```powershell
pip install -r requirements.txt
```

### 4. Initialize Database (Optional — also auto-runs on app start)
```powershell
python database.py
```

### 5. Run SmartCanteen Server
```powershell
python app.py
```

Open your browser and visit:
- **Student Website:** http://127.0.0.1:5000/
- **Food Menu:** http://127.0.0.1:5000/menu
- **Order Tracking:** http://127.0.0.1:5000/order-tracking
- **Owner Dashboard:** http://127.0.0.1:5000/owner
- **Admin Dashboard:** http://127.0.0.1:5000/admin

---

## Default Staff & Admin Credentials (Demo / Testing)

| Portal | Role | Username | Password |
| :--- | :--- | :--- | :--- |
| **Owner Dashboard** (`/owner`) | Canteen Owner | `owner` | `owner123` |
| **Owner Dashboard** (`/owner`) | Kitchen Staff | `kitchen1` | `kitchen123` |
| **Admin Dashboard** (`/admin`) | Administrator | `admin` | `admin123` |

*(Students never need an account or password to browse and order.)*

---

## Running Automated Tests

```powershell
python -m unittest discover -s tests -v
```

---

## Deploying a Vercel Demo

Vercel can host this Flask app for a demo. Import the GitHub repository into
Vercel and deploy with the Python 3.12 runtime. Configure a unique
`SMARTCANTEEN_SECRET_KEY` environment variable in the Vercel project settings
for stable sessions; without it, the app generates a temporary key per
function instance.

**Important:** this app uses SQLite. On Vercel it uses the temporary `/tmp`
directory, so orders and other changes can disappear when a function instance
restarts and may not be shared between instances. Do not use this deployment
for real canteen operations or production orders without migrating to a
persistent database. UPI payments are real transfers but are not automatically
verified; staff must check receipt in the bank app before confirming an order.
