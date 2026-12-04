"""Database schema initialization, connection helper, and seed data for SmartCanteen."""

import json
import os
import secrets
import sqlite3
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from werkzeug.security import generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = BASE_DIR / "database" / "smartcanteen.db"


def get_db_path() -> Path:
    """Return the active SQLite database path."""
    env_path = os.environ.get("SMARTCANTEEN_DB_PATH")
    if env_path:
        return Path(env_path)
    if os.environ.get("VERCEL"):
        return Path(tempfile.gettempdir()) / "smartcanteen.db"
    return DEFAULT_DB_PATH


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Open a SQLite connection with foreign keys enabled and dict-like rows."""
    target = Path(db_path) if db_path else get_db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def now_iso() -> str:
    """Return local timestamp string in ISO-like format YYYY-MM-DD HH:MM:SS."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_str() -> str:
    """Return today's date as YYYY-MM-DD."""
    return datetime.now().strftime("%Y-%m-%d")


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS food_categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    slug TEXT NOT NULL UNIQUE,
    icon TEXT NOT NULL DEFAULT '🍽️',
    description TEXT NOT NULL DEFAULT '',
    display_order INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS food_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category_id INTEGER NOT NULL REFERENCES food_categories(id) ON DELETE RESTRICT,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    price REAL NOT NULL CHECK(price >= 0),
    food_type TEXT NOT NULL CHECK(food_type IN ('Veg', 'Non-Veg')),
    image_url TEXT NOT NULL,
    availability_status TEXT NOT NULL DEFAULT 'Available'
        CHECK(availability_status IN ('Available', 'Sold Out', 'Temporarily Unavailable')),
    is_special INTEGER NOT NULL DEFAULT 0,
    is_popular INTEGER NOT NULL DEFAULT 0,
    prep_time_mins INTEGER NOT NULL DEFAULT 10,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pickup_slots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slot_label TEXT NOT NULL UNIQUE,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    max_capacity INTEGER NOT NULL DEFAULT 25 CHECK(max_capacity >= 1),
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_uid TEXT NOT NULL UNIQUE,
    token_number TEXT NOT NULL,
    student_name TEXT NOT NULL,
    roll_number TEXT NOT NULL,
    department TEXT NOT NULL,
    class_section TEXT NOT NULL,
    contact_number TEXT NOT NULL,
    pickup_date TEXT NOT NULL,
    slot_id INTEGER NOT NULL REFERENCES pickup_slots(id) ON DELETE RESTRICT,
    pickup_slot_label TEXT NOT NULL,
    is_group_order INTEGER NOT NULL DEFAULT 0,
    group_name TEXT DEFAULT '',
    group_members TEXT DEFAULT '[]',
    special_instructions TEXT DEFAULT '',
    subtotal REAL NOT NULL CHECK(subtotal >= 0),
    tax_amount REAL NOT NULL DEFAULT 0 CHECK(tax_amount >= 0),
    total_amount REAL NOT NULL CHECK(total_amount >= 0),
    payment_method TEXT NOT NULL CHECK(payment_method IN ('UPI', 'Cash')),
    payment_status TEXT NOT NULL DEFAULT 'Pending'
        CHECK(payment_status IN ('Pending', 'Paid', 'Cash on Pickup', 'Failed', 'Refunded')),
    order_status TEXT NOT NULL DEFAULT 'Order Placed'
        CHECK(order_status IN (
            'Order Placed', 'Order Accepted', 'Preparing',
            'Ready for Pickup', 'Collected', 'Cancelled'
        )),
    qr_token TEXT NOT NULL UNIQUE,
    qr_verified INTEGER NOT NULL DEFAULT 0,
    qr_verified_at TEXT,
    cancel_reason TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    food_item_id INTEGER NOT NULL REFERENCES food_items(id) ON DELETE RESTRICT,
    item_name TEXT NOT NULL,
    food_type TEXT NOT NULL DEFAULT 'Veg',
    unit_price REAL NOT NULL CHECK(unit_price >= 0),
    quantity INTEGER NOT NULL CHECK(quantity > 0),
    line_total REAL NOT NULL CHECK(line_total >= 0),
    member_label TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    order_uid TEXT NOT NULL,
    payment_method TEXT NOT NULL CHECK(payment_method IN ('UPI', 'Cash')),
    amount REAL NOT NULL CHECK(amount >= 0),
    gateway_mode TEXT NOT NULL,
    gateway_order_id TEXT UNIQUE,
    verification_challenge TEXT,
    transaction_ref TEXT,
    payer_vpa_masked TEXT DEFAULT '',
    status TEXT NOT NULL CHECK(status IN ('Initiated', 'Verified', 'Pending Cash', 'Collected', 'Failed')),
    verified_by TEXT DEFAULT '',
    verified_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER REFERENCES orders(id) ON DELETE CASCADE,
    order_uid TEXT,
    recipient_type TEXT NOT NULL CHECK(recipient_type IN ('student', 'owner', 'admin')),
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    event_type TEXT NOT NULL,
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    order_uid TEXT NOT NULL UNIQUE,
    student_name TEXT NOT NULL,
    roll_number TEXT NOT NULL,
    rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
    food_rating INTEGER NOT NULL DEFAULT 5 CHECK(food_rating BETWEEN 1 AND 5),
    speed_rating INTEGER NOT NULL DEFAULT 5 CHECK(speed_rating BETWEEN 1 AND 5),
    comment TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS staff_accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'owner' CHECK(role IN ('owner', 'kitchen_staff', 'cashier')),
    password_hash TEXT NOT NULL,
    phone TEXT DEFAULT '',
    is_active INTEGER NOT NULL DEFAULT 1,
    last_login TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    email TEXT DEFAULT '',
    password_hash TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    last_login TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS system_settings (
    setting_key TEXT PRIMARY KEY,
    setting_value TEXT NOT NULL,
    description TEXT DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_orders_pickup_slot ON orders(pickup_date, slot_id, order_status);
CREATE INDEX IF NOT EXISTS idx_orders_uid ON orders(order_uid);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(order_status);
CREATE INDEX IF NOT EXISTS idx_order_items_order ON order_items(order_id);
CREATE INDEX IF NOT EXISTS idx_notifications_order ON notifications(order_uid, recipient_type);
"""


def init_db(db_path: Path | None = None, seed: bool = True) -> None:
    """Create all tables and optionally seed sample data if empty."""
    conn = get_connection(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
        if seed:
            _seed_initial_data(conn)
        conn.execute(
            """UPDATE system_settings
               SET setting_value = '6304764326@ybl'
               WHERE setting_key = 'merchant_upi_vpa'
                 AND setting_value = 'smartcanteen.bvc@oksbi'"""
        )
        conn.execute(
            """UPDATE system_settings
               SET setting_value = 'MANUAL_UPI'
               WHERE setting_key = 'payment_gateway_mode'
                 AND setting_value = 'TEST_MODE'"""
        )
        conn.commit()
    finally:
        conn.close()


def _seed_initial_data(conn: sqlite3.Connection) -> None:
    """Populate initial categories, menu items, slots, accounts, settings, and sample orders."""
    ts = now_iso()

    # 1. Seed Categories (4 Meal-Time Categories)
    existing_cats = conn.execute("SELECT COUNT(*) FROM food_categories").fetchone()[0]
    if existing_cats == 0:
        categories = [
            ("Morning Breakfast", "morning-breakfast", "", "Fresh morning tiffins, dosas, idlis & hot breakfasts", 1),
            ("Afternoon Lunch", "afternoon-lunch", "", "Wholesome South Indian meals, dum biryanis & rice combos", 2),
            ("Evening Snacks", "evening-snacks", "", "Crispy samosas, bajjis, puffs, sandwiches & hot beverages", 3),
            ("Night Dinner", "night-dinner", "", "Fresh chapatis, parottas, dosas, fried rice & noodles", 4),
        ]
        conn.executemany(
            """INSERT INTO food_categories (name, slug, icon, description, display_order, is_active, created_at)
               VALUES (?, ?, ?, ?, ?, 1, ?)""",
            [(n, s, i, d, o, ts) for n, s, i, d, o in categories],
        )

    cat_map = {
        row["name"]: row["id"]
        for row in conn.execute("SELECT id, name FROM food_categories").fetchall()
    }

    # 2. Seed Food Items (63 BVC SmartCanteen Menu Items with Real Food Photographs)
    existing_items = conn.execute("SELECT COUNT(*) FROM food_items").fetchone()[0]
    if existing_items == 0:
        items = [
            # A. Morning Breakfast (15 items)
            ("Morning Breakfast", "Idli", "Soft, fluffy steamed rice-lentil cakes served with fresh coconut chutney.", 25.0, "Veg", "/static/images/food/idli.jpg", "Available", 0, 1, 5),
            ("Morning Breakfast", "Idli Sambar", "Steamed fluffy idlis immersed in piping hot BVC special sambar and coconut chutney.", 30.0, "Veg", "/static/images/food/idli-sambar.jpg", "Available", 0, 1, 5),
            ("Morning Breakfast", "Masala Dosa", "Crispy golden dosa stuffed with delicious spiced potato masala, chutney & sambar.", 40.0, "Veg", "/static/images/food/masala-dosa.jpg", "Available", 1, 1, 8),
            ("Morning Breakfast", "Plain Dosa", "Thin, crispy golden roasted dosa served with coconut chutney & hot sambar.", 25.0, "Veg", "/static/images/food/plain-dosa.jpg", "Available", 0, 1, 6),
            ("Morning Breakfast", "Onion Dosa", "Crispy dosa topped with finely chopped onions, green chillies & coriander.", 35.0, "Veg", "/static/images/food/onion-dosa.jpg", "Available", 0, 0, 7),
            ("Morning Breakfast", "Mysore Masala Dosa", "Spicy red-garlic chutney layered dosa filled with savory potato masala.", 45.0, "Veg", "/static/images/food/mysore-masala-dosa.jpg", "Available", 1, 1, 8),
            ("Morning Breakfast", "Puri", "Hot puffed golden whole-wheat pooris served fresh from the kadai.", 40.0, "Veg", "/static/images/food/puri.jpg", "Available", 0, 0, 6),
            ("Morning Breakfast", "Poori with Curry", "Fluffy golden pooris paired with comforting spiced potato-onion masala curry.", 40.0, "Veg", "/static/images/food/poori-with-curry.jpg", "Available", 0, 1, 7),
            ("Morning Breakfast", "Upma", "Warm, savory semolina upma tempered with mustard seeds, curry leaves & cashews.", 25.0, "Veg", "/static/images/food/upma.jpg", "Available", 0, 0, 5),
            ("Morning Breakfast", "Pongal", "Creamy ghee-rich Ven Pongal with black pepper, cumin & roasted cashews.", 30.0, "Veg", "/static/images/food/pongal.jpg", "Available", 0, 0, 6),
            ("Morning Breakfast", "Medu Vada", "Crispy golden urad dal doughnuts with a soft center, served with sambar & chutney.", 25.0, "Veg", "/static/images/food/medu-vada.jpg", "Available", 0, 1, 7),
            ("Morning Breakfast", "Onion Vada", "Crunchy spiced lentil fritters studded with sweet onions and curry leaves.", 30.0, "Veg", "/static/images/food/onion-vada.jpg", "Available", 0, 0, 7),
            ("Morning Breakfast", "Chapati", "Soft whole-wheat chapatis cooked fresh on the tawa, light and wholesome.", 30.0, "Veg", "/static/images/food/chapati.jpg", "Available", 0, 0, 6),
            ("Morning Breakfast", "Bread Omelette", "Toasted bread slices layered with a spiced two-egg masala omelette.", 40.0, "Non-Veg", "/static/images/food/bread-omelette.jpg", "Available", 0, 1, 5),
            ("Morning Breakfast", "Egg Dosa", "Crispy dosa topped with a seasoned beaten egg, pepper & chopped onions.", 45.0, "Non-Veg", "/static/images/food/egg-dosa.jpg", "Available", 0, 0, 7),

            # B. Afternoon Lunch (15 items)
            ("Afternoon Lunch", "South Indian Veg Meals", "Traditional wholesome meal with steamed rice, sambar, rasam, dal, veg curry, curd & papad.", 70.0, "Veg", "/static/images/food/veg-meals.jpg", "Available", 0, 1, 6),
            ("Afternoon Lunch", "Special Meals", "Grand Andhra-style festive thali with flavored rice, two curries, pappu, sambar, sweet & curd.", 90.0, "Veg", "/static/images/food/special-meals.jpg", "Available", 1, 1, 8),
            ("Afternoon Lunch", "Chicken Biryani", "Aromatic basmati rice slow-cooked in dum with spiced tender chicken, served with raita & salan.", 130.0, "Non-Veg", "/static/images/food/chicken-biryani.jpg", "Available", 1, 1, 10),
            ("Afternoon Lunch", "Veg Biryani", "Fragrant basmati rice layered with fresh vegetables, mint & whole spices, served with raita.", 90.0, "Veg", "/static/images/food/veg-biryani.jpg", "Available", 0, 1, 10),
            ("Afternoon Lunch", "Egg Biryani", "Spiced masala boiled eggs nestled in flavorful dum biryani rice with cooling raita.", 100.0, "Non-Veg", "/static/images/food/egg-biryani.jpg", "Available", 0, 0, 8),
            ("Afternoon Lunch", "Chicken Fried Rice", "Wok-tossed rice with juicy chicken strips, egg, crunchy veggies & soy seasoning.", 100.0, "Non-Veg", "/static/images/food/chicken-fried-rice.jpg", "Available", 0, 1, 10),
            ("Afternoon Lunch", "Veg Fried Rice", "Classic street-style wok-tossed rice with crisp vegetables, spring onions & pepper.", 75.0, "Veg", "/static/images/food/veg-fried-rice.jpg", "Available", 0, 1, 8),
            ("Afternoon Lunch", "Tomato Rice", "Tangy, spiced South Indian tomato rice tempered with curry leaves & roasted peanuts.", 45.0, "Veg", "/static/images/food/tomato-rice.jpg", "Available", 0, 0, 5),
            ("Afternoon Lunch", "Lemon Rice", "Zesty turmeric rice tossed with mustard seeds, green chillies, peanuts & fresh lemon.", 45.0, "Veg", "/static/images/food/lemon-rice.jpg", "Available", 0, 0, 5),
            ("Afternoon Lunch", "Curd Rice", "Cool, creamy tempered yogurt rice finished with mustard, ginger & pomegranate.", 40.0, "Veg", "/static/images/food/curd-rice.jpg", "Available", 0, 1, 4),
            ("Afternoon Lunch", "Sambar Rice", "Comforting hot rice simmered with lentil sambar, vegetables & a touch of ghee.", 45.0, "Veg", "/static/images/food/sambar-rice.jpg", "Available", 0, 0, 5),
            ("Afternoon Lunch", "Dal Rice", "Home-style steamed rice served with warm, protein-rich yellow dal & pickle.", 50.0, "Veg", "/static/images/food/dal-rice.jpg", "Available", 0, 0, 5),
            ("Afternoon Lunch", "Chapati with Curry", "Soft whole-wheat chapatis paired with rich, freshly cooked seasonal vegetable curry.", 35.0, "Veg", "/static/images/food/chapati-with-curry.jpg", "Available", 0, 0, 7),
            ("Afternoon Lunch", "Chicken Curry with Rice", "Steamed white rice served with spicy Andhra-style home-cooked chicken curry.", 110.0, "Non-Veg", "/static/images/food/chicken-curry-with-rice.jpg", "Available", 1, 0, 8),
            ("Afternoon Lunch", "Paneer Curry with Rice", "Fragrant steamed rice paired with creamy, spiced paneer butter masala gravy.", 95.0, "Veg", "/static/images/food/paneer-curry-with-rice.jpg", "Available", 0, 0, 8),

            # C. Evening Snacks (18 items)
            ("Evening Snacks", "Samosa", "Crispy golden triangular pastry stuffed with spiced potatoes & green peas, with chutney.", 20.0, "Veg", "/static/images/food/samosa.jpg", "Available", 0, 1, 4),
            ("Evening Snacks", "Onion Pakoda", "Crunchy deep-fried gram-flour onion fritters spiced with green chillies & ajwain.", 25.0, "Veg", "/static/images/food/onion-pakoda.jpg", "Available", 0, 1, 5),
            ("Evening Snacks", "Mirchi Bajji", "Coastal Andhra specialty stuffed green chillies dipped in crisp gram batter.", 25.0, "Veg", "/static/images/food/mirchi-bajji.jpg", "Available", 0, 1, 5),
            ("Evening Snacks", "Punugulu", "Hot, crispy bite-sized Andhra rice-lentil fritters served with spicy tomato chutney.", 25.0, "Veg", "/static/images/food/punugulu.jpg", "Available", 1, 1, 6),
            ("Evening Snacks", "Mysore Bonda", "Golden, fluffy deep-fried maida dumplings with coconut & ginger, served with chutney.", 25.0, "Veg", "/static/images/food/mysore-bonda.jpg", "Available", 0, 0, 6),
            ("Evening Snacks", "Veg Sandwich", "Grilled golden bread stuffed with spiced veggies, cucumber, tomato & mint chutney.", 40.0, "Veg", "/static/images/food/veg-sandwich.jpg", "Available", 0, 0, 6),
            ("Evening Snacks", "Egg Puff", "Flaky, oven-baked golden puff pastry filled with masala boiled egg & caramelized onions.", 30.0, "Non-Veg", "/static/images/food/egg-puff.jpg", "Available", 0, 1, 3),
            ("Evening Snacks", "Veg Puff", "Crisp multi-layered puff pastry stuffed with pepper-spiced mixed vegetables.", 20.0, "Veg", "/static/images/food/veg-puff.jpg", "Available", 0, 0, 3),
            ("Evening Snacks", "Chicken Puff", "Golden flaky bakery puff filled with savory minced spiced chicken.", 40.0, "Non-Veg", "/static/images/food/chicken-puff.jpg", "Available", 0, 0, 4),
            ("Evening Snacks", "French Fries", "Crispy golden potato fries lightly salted and served hot with ketchup.", 40.0, "Veg", "/static/images/food/french-fries.jpg", "Available", 0, 1, 6),
            ("Evening Snacks", "Spring Rolls", "Crunchy golden rolls stuffed with stir-fried vegetables & tangy schezwan dip.", 50.0, "Veg", "/static/images/food/spring-rolls.jpg", "Available", 0, 0, 7),
            ("Evening Snacks", "Cutlet", "Crispy breadcrumb-coated spiced vegetable & potato patties served with sauce.", 30.0, "Veg", "/static/images/food/cutlet.jpg", "Available", 0, 0, 6),
            ("Evening Snacks", "Bread Bajji", "Soft bread triangles dipped in spiced gram-flour batter and fried golden.", 25.0, "Veg", "/static/images/food/bread-bajji.jpg", "Available", 0, 0, 5),
            ("Evening Snacks", "Chicken Nuggets", "Crispy, tender bite-sized golden chicken nuggets served with dipping sauce.", 70.0, "Non-Veg", "/static/images/food/chicken-nuggets.jpg", "Available", 0, 1, 7),
            ("Evening Snacks", "Tea", "Hot, refreshing Indian masala chai brewed with cardamom, ginger & milk.", 15.0, "Veg", "/static/images/food/tea.jpg", "Available", 0, 1, 3),
            ("Evening Snacks", "Coffee", "Authentic South Indian frothy hot filter coffee brewed fresh.", 20.0, "Veg", "/static/images/food/coffee.jpg", "Available", 0, 1, 3),
            ("Evening Snacks", "Fresh Fruit Juice", "Chilled, freshly squeezed seasonal fruit juice served without artificial flavors.", 35.0, "Veg", "/static/images/food/fresh-fruit-juice.jpg", "Available", 0, 0, 4),
            ("Evening Snacks", "Badam Milk", "Rich chilled almond milk infused with saffron, cardamom & crushed pistachios.", 35.0, "Veg", "/static/images/food/badam-milk.jpg", "Available", 0, 0, 3),

            # D. Night Dinner (15 items)
            ("Night Dinner", "Chapati", "Soft, warm whole-wheat chapatis prepared fresh for a light evening dinner.", 30.0, "Veg", "/static/images/food/dinner-chapati.jpg", "Available", 0, 0, 6),
            ("Night Dinner", "Parotta", "Flaky, layered golden Malabar parotta served hot with flavorful salna curry.", 50.0, "Veg", "/static/images/food/parotta.jpg", "Available", 0, 1, 8),
            ("Night Dinner", "Plain Dosa", "Crispy golden dinner dosa served with fresh coconut chutney & hot sambar.", 25.0, "Veg", "/static/images/food/dinner-plain-dosa.jpg", "Available", 0, 0, 6),
            ("Night Dinner", "Masala Dosa", "Golden roasted dosa filled with warm spiced potato masala & chutneys.", 40.0, "Veg", "/static/images/food/dinner-masala-dosa.jpg", "Available", 0, 1, 8),
            ("Night Dinner", "Idli", "Steamed soft idlis served hot with sambar and coconut chutney for dinner.", 25.0, "Veg", "/static/images/food/dinner-idli.jpg", "Available", 0, 0, 5),
            ("Night Dinner", "Veg Fried Rice", "Hot wok-tossed vegetable fried rice with aromatic spices & spring onions.", 75.0, "Veg", "/static/images/food/dinner-veg-fried-rice.jpg", "Available", 0, 1, 8),
            ("Night Dinner", "Chicken Fried Rice", "Savory wok-tossed rice loaded with tender chicken, egg & soy flavors.", 100.0, "Non-Veg", "/static/images/food/dinner-chicken-fried-rice.jpg", "Available", 0, 1, 10),
            ("Night Dinner", "Veg Noodles", "Street-style stir-fried noodles tossed with crunchy cabbage, carrots & capsicum.", 75.0, "Veg", "/static/images/food/veg-noodles.jpg", "Available", 0, 0, 8),
            ("Night Dinner", "Egg Noodles", "Wok-tossed noodles with scrambled egg, crisp veggies & savory sauces.", 85.0, "Non-Veg", "/static/images/food/egg-noodles.jpg", "Available", 0, 0, 8),
            ("Night Dinner", "Chicken Noodles", "Fiery wok-tossed noodles with shredded chicken, vegetables & Schezwan spice.", 100.0, "Non-Veg", "/static/images/food/chicken-noodles.jpg", "Available", 1, 1, 10),
            ("Night Dinner", "Tomato Rice", "Comforting spiced tomato rice tempered with curry leaves & aromatic spices.", 45.0, "Veg", "/static/images/food/dinner-tomato-rice.jpg", "Available", 0, 0, 5),
            ("Night Dinner", "Curd Rice", "Soothing chilled yogurt rice tempered with mustard seeds & curry leaves.", 40.0, "Veg", "/static/images/food/dinner-curd-rice.jpg", "Available", 0, 0, 4),
            ("Night Dinner", "Paneer Curry", "Rich, creamy tomato-cashew gravy cooked with soft cottage cheese cubes.", 90.0, "Veg", "/static/images/food/paneer-curry.jpg", "Available", 0, 0, 9),
            ("Night Dinner", "Dal Tadka with Rice", "Steamed basmati rice served with smoky garlic-tempered yellow dal tadka.", 65.0, "Veg", "/static/images/food/dal-tadka-with-rice.jpg", "Available", 0, 0, 7),
            ("Night Dinner", "Chicken Curry with Rice", "Warm steamed rice paired with spicy homestyle chicken masala curry.", 110.0, "Non-Veg", "/static/images/food/dinner-chicken-curry-with-rice.jpg", "Available", 0, 0, 8),
        ]
        conn.executemany(
            """INSERT INTO food_items (
                   category_id, name, description, price, food_type, image_url,
                   availability_status, is_special, is_popular, prep_time_mins, created_at, updated_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (cat_map[c], name, desc, price, ftype, img, avail, spec, pop, prep, ts, ts)
                for c, name, desc, price, ftype, img, avail, spec, pop, prep in items
            ],
        )

    # 3. Seed Pickup Slots
    existing_slots = conn.execute("SELECT COUNT(*) FROM pickup_slots").fetchone()[0]
    if existing_slots == 0:
        slots = [
            ("08:30 AM – 09:00 AM", "08:30", "09:00", 20),
            ("10:30 AM – 10:45 AM", "10:30", "10:45", 20),
            ("12:00 PM – 12:15 PM", "12:00", "12:15", 25),
            ("12:15 PM – 12:30 PM", "12:15", "12:30", 25),
            ("12:30 PM – 12:45 PM", "12:30", "12:45", 30),
            ("12:45 PM – 01:00 PM", "12:45", "13:00", 30),
            ("01:00 PM – 01:15 PM", "13:00", "13:15", 25),
            ("03:30 PM – 04:00 PM", "15:30", "16:00", 20),
        ]
        conn.executemany(
            """INSERT INTO pickup_slots (slot_label, start_time, end_time, max_capacity, is_active, created_at)
               VALUES (?, ?, ?, ?, 1, ?)""",
            [(lbl, st, et, cap, ts) for lbl, st, et, cap in slots],
        )

    # 4. Seed Staff Accounts (Owner & Kitchen Staff)
    existing_staff = conn.execute("SELECT COUNT(*) FROM staff_accounts").fetchone()[0]
    if existing_staff == 0:
        staff = [
            ("owner", "Ramesh Naidu (Canteen Owner)", "owner", generate_password_hash("owner123"), "9848012345"),
            ("kitchen1", "Suresh Kumar (Head Chef)", "kitchen_staff", generate_password_hash("kitchen123"), "9848054321"),
        ]
        conn.executemany(
            """INSERT INTO staff_accounts (username, full_name, role, password_hash, phone, is_active, created_at)
               VALUES (?, ?, ?, ?, ?, 1, ?)""",
            [(u, fn, r, pw, ph, ts) for u, fn, r, pw, ph in staff],
        )

    # 5. Seed Admin Accounts
    existing_admin = conn.execute("SELECT COUNT(*) FROM admin_accounts").fetchone()[0]
    if existing_admin == 0:
        conn.execute(
            """INSERT INTO admin_accounts (username, full_name, email, password_hash, is_active, created_at)
               VALUES (?, ?, ?, ?, 1, ?)""",
            (
                "admin",
                "BVC Canteen Administrator",
                "canteen.admin@bvcgroup.in",
                generate_password_hash("admin123"),
                ts,
            ),
        )

    # 6. Seed System Settings
    existing_settings = conn.execute("SELECT COUNT(*) FROM system_settings").fetchone()[0]
    if existing_settings == 0:
        settings = [
            ("canteen_name", "SmartCanteen BVC", "Display name of the canteen"),
            ("institution_name", "BONAM VENKATA CHALAMAYYA ENGINEERING COLLEGE (BVC), ODALAREVU", "College name"),
            ("merchant_upi_vpa", "6304764326@ybl", "Merchant UPI VPA shown with the payment QR"),
            ("merchant_name", "BVC SmartCanteen Odalarevu", "Merchant payee name in UPI QR"),
            ("tax_percent", "0", "GST / service tax percentage (0 for subsidized campus canteen)"),
            ("allow_cancel_before_preparing", "1", "Allow student order cancellation only before Preparing stage"),
            ("payment_gateway_mode", "MANUAL_UPI", "UPI transfers are manually confirmed by canteen staff"),
            ("contact_phone", "+91 63047 64326", "Canteen helpdesk contact number"),
            ("contact_email", "smartcanteen@bvcec.edu.in", "Canteen support email"),
            ("canteen_hours", "08:00 AM – 05:30 PM (Mon – Sat)", "Operating hours"),
        ]
        conn.executemany(
            """INSERT INTO system_settings (setting_key, setting_value, description, updated_at)
               VALUES (?, ?, ?, ?)""",
            [(k, v, d, ts) for k, v, d in settings],
        )

    # 7. Seed Realistic Sample Orders for Initial Analytics & Live Demo
    existing_orders = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    if existing_orders == 0:
        demo_name_exists = conn.execute(
            "SELECT COUNT(*) FROM food_items WHERE name = 'Chicken Biryani'"
        ).fetchone()[0]
        if demo_name_exists:
            _seed_sample_orders(conn)

    conn.commit()


def _seed_sample_orders(conn: sqlite3.Connection) -> None:
    """Insert a handful of historical and active orders so dashboards & analytics work immediately."""
    item_rows = conn.execute("SELECT id, name, price, food_type FROM food_items").fetchall()
    items_by_name = {r["name"]: dict(r) for r in item_rows}
    slots = conn.execute("SELECT id, slot_label FROM pickup_slots ORDER BY start_time").fetchall()
    slot_map = {r["slot_label"]: r["id"] for r in slots}

    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    yesterday = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    two_days_ago = (now - timedelta(days=2)).strftime("%Y-%m-%d")

    sample_orders = [
        {
            "order_uid": "SC-DEMO-1001",
            "token": "BVC-101",
            "student_name": "Kiran Sai",
            "roll": "23221A0512",
            "dept": "CSE",
            "sec": "III-A",
            "phone": "9876543210",
            "pickup_date": today,
            "slot_label": "12:30 PM – 12:45 PM",
            "payment_method": "UPI",
            "payment_status": "Paid",
            "order_status": "Preparing",
            "is_group": 0,
            "group_name": "",
            "group_members": "[]",
            "created_at": (now - timedelta(minutes=25)).strftime("%Y-%m-%d %H:%M:%S"),
            "items": [("Chicken Biryani", 1, ""), ("Badam Milk", 1, "")],
            "feedback": None,
        },
        {
            "order_uid": "SC-DEMO-1002",
            "token": "BVC-102",
            "student_name": "Priya Darshini",
            "roll": "23221A0428",
            "dept": "ECE",
            "sec": "III-B",
            "phone": "9123456789",
            "pickup_date": today,
            "slot_label": "12:15 PM – 12:30 PM",
            "payment_method": "Cash",
            "payment_status": "Cash on Pickup",
            "order_status": "Ready for Pickup",
            "is_group": 0,
            "group_name": "",
            "group_members": "[]",
            "created_at": (now - timedelta(minutes=38)).strftime("%Y-%m-%d %H:%M:%S"),
            "items": [("Masala Dosa", 2, ""), ("Coffee", 2, "")],
            "feedback": None,
        },
        {
            "order_uid": "SC-DEMO-1003",
            "token": "BVC-103",
            "student_name": "Arjun Varma",
            "roll": "24221A0544",
            "dept": "CSE",
            "sec": "II-A",
            "phone": "9988776655",
            "pickup_date": today,
            "slot_label": "12:45 PM – 01:00 PM",
            "payment_method": "UPI",
            "payment_status": "Paid",
            "order_status": "Order Placed",
            "is_group": 1,
            "group_name": "CSE II-A Bench 4 Squad",
            "group_members": json.dumps(["Arjun Varma (24221A0544)", "Neha Reddy (24221A0549)", "Teja K (24221A0552)"]),
            "created_at": (now - timedelta(minutes=8)).strftime("%Y-%m-%d %H:%M:%S"),
            "items": [
                ("Chicken Biryani", 2, "Arjun & Teja"),
                ("Veg Biryani", 1, "Neha Reddy"),
                ("Badam Milk", 3, "Shared"),
            ],
            "feedback": None,
        },
        {
            "order_uid": "SC-DEMO-1004",
            "token": "BVC-104",
            "student_name": "Sneha Latha",
            "roll": "22221A0215",
            "dept": "EEE",
            "sec": "IV-A",
            "phone": "9012345678",
            "pickup_date": today,
            "slot_label": "12:00 PM – 12:15 PM",
            "payment_method": "UPI",
            "payment_status": "Paid",
            "order_status": "Collected",
            "is_group": 0,
            "group_name": "",
            "group_members": "[]",
            "created_at": (now - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S"),
            "items": [("South Indian Veg Meals", 1, ""), ("Idli Sambar", 1, "")],
            "feedback": (5, 5, 5, "Super quick pickup right at 12 PM without standing in any line!"),
        },
        {
            "order_uid": "SC-DEMO-1005",
            "token": "BVC-091",
            "student_name": "Manoj Kumar",
            "roll": "23221A0311",
            "dept": "MECH",
            "sec": "III-A",
            "phone": "9345678901",
            "pickup_date": yesterday,
            "slot_label": "12:30 PM – 12:45 PM",
            "payment_method": "UPI",
            "payment_status": "Paid",
            "order_status": "Collected",
            "is_group": 0,
            "group_name": "",
            "group_members": "[]",
            "created_at": (now - timedelta(days=1, hours=2)).strftime("%Y-%m-%d %H:%M:%S"),
            "items": [("Chicken Curry with Rice", 1, ""), ("Tea", 1, "")],
            "feedback": (4, 5, 4, "Delicious chicken curry and hot chai!"),
        },
        {
            "order_uid": "SC-DEMO-1006",
            "token": "BVC-078",
            "student_name": "Divya Sri",
            "roll": "24221A0409",
            "dept": "ECE",
            "sec": "II-A",
            "phone": "9456789012",
            "pickup_date": two_days_ago,
            "slot_label": "01:00 PM – 01:15 PM",
            "payment_method": "Cash",
            "payment_status": "Paid",
            "order_status": "Collected",
            "is_group": 0,
            "group_name": "",
            "group_members": "[]",
            "created_at": (now - timedelta(days=2, hours=1)).strftime("%Y-%m-%d %H:%M:%S"),
            "items": [("Veg Fried Rice", 1, ""), ("Samosa", 2, "")],
            "feedback": (5, 4, 5, "Token system makes lunch break so peaceful."),
        },
    ]

    for od in sample_orders:
        subtotal = sum(items_by_name[name]["price"] * qty for name, qty, _ in od["items"])
        qr_token = f"QR-{od['order_uid']}-{secrets.token_hex(4).upper()}"
        slot_id = slot_map[od["slot_label"]]
        verified = 1 if od["order_status"] == "Collected" else 0
        verified_at = od["created_at"] if verified else None

        cur = conn.execute(
            """INSERT INTO orders (
                   order_uid, token_number, student_name, roll_number, department, class_section,
                   contact_number, pickup_date, slot_id, pickup_slot_label, is_group_order,
                   group_name, group_members, special_instructions, subtotal, tax_amount, total_amount,
                   payment_method, payment_status, order_status, qr_token, qr_verified, qr_verified_at,
                   created_at, updated_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                od["order_uid"], od["token"], od["student_name"], od["roll"], od["dept"],
                od["sec"], od["phone"], od["pickup_date"], slot_id, od["slot_label"],
                od["is_group"], od["group_name"], od["group_members"], subtotal, subtotal,
                od["payment_method"], od["payment_status"], od["order_status"], qr_token,
                verified, verified_at, od["created_at"], od["created_at"],
            ),
        )
        order_id = cur.lastrowid

        for name, qty, member in od["items"]:
            it = items_by_name[name]
            conn.execute(
                """INSERT INTO order_items (
                       order_id, food_item_id, item_name, food_type, unit_price, quantity, line_total, member_label
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (order_id, it["id"], it["name"], it["food_type"], it["price"], qty, it["price"] * qty, member),
            )

        pay_status = (
            "Verified" if (od["payment_method"] == "UPI" and od["payment_status"] == "Paid")
            else ("Collected" if od["payment_status"] == "Paid" else "Pending Cash")
        )
        conn.execute(
            """INSERT INTO payments (
                   order_id, order_uid, payment_method, amount, gateway_mode, gateway_order_id,
                   transaction_ref, payer_vpa_masked, status, verified_by, verified_at, created_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                order_id,
                od["order_uid"],
                od["payment_method"],
                subtotal,
                "TEST_UPI_GATEWAY" if od["payment_method"] == "UPI" else "CASH_COUNTER",
                f"GW-{od['order_uid']}",
                f"TXN{od['order_uid'].replace('-', '')}" if pay_status in ("Verified", "Collected") else None,
                "student***@oksbi" if od["payment_method"] == "UPI" else "",
                pay_status,
                "system_seed" if pay_status in ("Verified", "Collected") else "",
                od["created_at"] if pay_status in ("Verified", "Collected") else None,
                od["created_at"],
            ),
        )

        conn.execute(
            """INSERT INTO notifications (
                   order_id, order_uid, recipient_type, title, message, event_type, is_read, created_at
               ) VALUES (?, ?, 'student', ?, ?, ?, 0, ?)""",
            (
                order_id,
                od["order_uid"],
                f"Order {od['order_status']}",
                f"Order {od['order_uid']} (Token {od['token']}) is currently {od['order_status']}.",
                od["order_status"],
                od["created_at"],
            ),
        )

        if od["feedback"]:
            rating, food_r, speed_r, comment = od["feedback"]
            conn.execute(
                """INSERT INTO feedback (
                       order_id, order_uid, student_name, roll_number, rating, food_rating, speed_rating, comment, created_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (order_id, od["order_uid"], od["student_name"], od["roll"], rating, food_r, speed_r, comment, od["created_at"]),
            )


if __name__ == "__main__":
    init_db()
    print(f"Database initialized at {get_db_path()}")
