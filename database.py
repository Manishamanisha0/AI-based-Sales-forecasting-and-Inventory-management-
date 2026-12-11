import sqlite3
import uuid
from pathlib import Path
from datetime import datetime

# Keep the database beside this file so Streamlit always opens the project DB,
# not a different database from the terminal's current working directory.
DB_PATH = Path(__file__).resolve().with_name("sales_inventory.db")


def get_connection():
    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _columns(conn, table):
    return {row["name"] for row in conn.execute(f'PRAGMA table_info("{table}")')}


def create_tables():
    """Create missing app tables and safely add app-facing product fields."""
    with get_connection() as conn:
        # These tables already exist in the supplied database in most cases.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS customers (
                customer_id TEXT PRIMARY KEY,
                customer_name TEXT NOT NULL,
                phone TEXT,
                email TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS products (
                product_id TEXT PRIMARY KEY,
                category TEXT NOT NULL,
                subcategory TEXT,
                supplier_id TEXT,
                price REAL NOT NULL DEFAULT 0,
                cost REAL NOT NULL DEFAULT 0,
                description TEXT DEFAULT '',
                FOREIGN KEY (supplier_id) REFERENCES suppliers(supplier_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS inventory (
                product_id TEXT PRIMARY KEY,
                opening_stock INTEGER NOT NULL DEFAULT 0,
                current_stock INTEGER NOT NULL DEFAULT 0,
                reorder_level INTEGER NOT NULL DEFAULT 10,
                last_updated TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (product_id) REFERENCES products(product_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS payments (
                transaction_id TEXT PRIMARY KEY,
                customer_id TEXT NOT NULL,
                payment_date TEXT NOT NULL,
                subtotal REAL NOT NULL DEFAULT 0,
                discount REAL NOT NULL DEFAULT 0,
                total_amount REAL NOT NULL DEFAULT 0,
                payment_method TEXT DEFAULT 'Cash',
                payment_status TEXT DEFAULT 'Paid',
                qr_token TEXT UNIQUE NOT NULL,
                FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS payment_items (
                item_id INTEGER PRIMARY KEY AUTOINCREMENT,
                transaction_id TEXT NOT NULL,
                product_id TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                price REAL NOT NULL,
                discount REAL NOT NULL DEFAULT 0,
                line_total REAL NOT NULL DEFAULT 0,
                FOREIGN KEY (transaction_id) REFERENCES payments(transaction_id),
                FOREIGN KEY (product_id) REFERENCES products(product_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS inventory_transactions (
                inventory_transaction_id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id TEXT NOT NULL,
                transaction_type TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                reference_id TEXT,
                transaction_date TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (product_id) REFERENCES products(product_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sales_history (
                sale_id INTEGER PRIMARY KEY AUTOINCREMENT,
                sale_date TEXT NOT NULL,
                product_id TEXT NOT NULL,
                units_sold INTEGER NOT NULL DEFAULT 0,
                price REAL NOT NULL DEFAULT 0,
                cost REAL NOT NULL DEFAULT 0,
                discount REAL NOT NULL DEFAULT 0,
                promotion_type TEXT DEFAULT 'No Promotion',
                revenue REAL NOT NULL DEFAULT 0,
                profit REAL NOT NULL DEFAULT 0,
                FOREIGN KEY (product_id) REFERENCES products(product_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sales (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_name TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                sale_date TEXT NOT NULL
            )
        """)

        # Additive migration: do not drop or rebuild existing products.
        product_cols = _columns(conn, "products")
        if "product_name" not in product_cols:
            conn.execute("ALTER TABLE products ADD COLUMN product_name TEXT")
        if "discount" not in product_cols:
            conn.execute("ALTER TABLE products ADD COLUMN discount REAL NOT NULL DEFAULT 0")
        conn.execute("""
            UPDATE products
            SET product_name = COALESCE(NULLIF(product_name, ''),
                                        NULLIF(subcategory, ''),
                                        product_id)
            WHERE product_name IS NULL OR TRIM(product_name) = ''
        """)
        # Ensure every existing product has an inventory row.
        conn.execute("""
            INSERT OR IGNORE INTO inventory
                (product_id, opening_stock, current_stock, reorder_level)
            SELECT product_id, 0, 0, 10 FROM products
        """)


def add_customer(customer_id, customer_name, phone="", email=""):
    with get_connection() as conn:
        conn.execute("""
            INSERT INTO customers (customer_id, customer_name, phone, email)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(customer_id) DO UPDATE SET
                customer_name=excluded.customer_name,
                phone=excluded.phone,
                email=excluded.email
        """, (customer_id.strip(), customer_name.strip(), phone.strip(), email.strip()))


def get_customer(customer_id):
    with get_connection() as conn:
        return conn.execute(
            "SELECT * FROM customers WHERE customer_id = ?",
            (customer_id,)
        ).fetchone()


def add_product(product_id, product_name, category, price, stock,
                discount=0, description=""):
    product_id = str(product_id).strip()
    product_name = str(product_name).strip()
    category = str(category).strip() or "General"
    with get_connection() as conn:
        conn.execute("""
            INSERT INTO products
                (product_id, category, subcategory, price, cost, description,
                 product_name, discount)
            VALUES (?, ?, ?, ?, 0, ?, ?, ?)
        """, (product_id, category, product_name, float(price),
              description or "", product_name, float(discount)))
        conn.execute("""
            INSERT INTO inventory
                (product_id, opening_stock, current_stock, reorder_level)
            VALUES (?, ?, ?, 10)
            ON CONFLICT(product_id) DO UPDATE SET
                opening_stock=excluded.opening_stock,
                current_stock=excluded.current_stock,
                last_updated=CURRENT_TIMESTAMP
        """, (product_id, int(stock), int(stock)))
        conn.execute("""
            INSERT INTO inventory_transactions
                (product_id, transaction_type, quantity, reference_id)
            VALUES (?, 'OPENING', ?, 'PRODUCT_CREATION')
        """, (product_id, int(stock)))


def get_products():
    with get_connection() as conn:
        rows = conn.execute("""
            SELECT p.product_id,
                   COALESCE(NULLIF(p.product_name, ''), NULLIF(p.subcategory, ''),
                            p.product_id) AS product_name,
                   p.category, p.price,
                   COALESCE(i.current_stock, 0) AS stock,
                   COALESCE(p.discount, 0) AS discount,
                   COALESCE(p.description, '') AS description
            FROM products p
            LEFT JOIN inventory i ON i.product_id = p.product_id
            ORDER BY p.product_id
        """).fetchall()
        return [tuple(row) for row in rows]


def get_product(product_id):
    with get_connection() as conn:
        row = conn.execute("""
            SELECT p.product_id,
                   COALESCE(NULLIF(p.product_name, ''), NULLIF(p.subcategory, ''),
                            p.product_id) AS product_name,
                   p.category, p.price,
                   COALESCE(i.current_stock, 0) AS stock,
                   COALESCE(p.discount, 0) AS discount,
                   COALESCE(p.description, '') AS description
            FROM products p
            LEFT JOIN inventory i ON i.product_id = p.product_id
            WHERE p.product_id = ?
        """, (product_id,)).fetchone()
        return tuple(row) if row else None


def get_product_names():
    return [row[1] for row in get_products()]


def get_inventory():
    with get_connection() as conn:
        rows = conn.execute("""
            SELECT COALESCE(NULLIF(p.product_name, ''), NULLIF(p.subcategory, ''),
                            p.product_id) AS product_name,
                   p.category, p.price, COALESCE(i.current_stock, 0) AS stock
            FROM products p
            LEFT JOIN inventory i ON i.product_id = p.product_id
            ORDER BY product_name
        """).fetchall()
        return [tuple(row) for row in rows]


def add_sale(product_name, quantity, sale_date=None):
    quantity = int(quantity)
    if quantity <= 0:
        raise ValueError("Quantity must be greater than zero.")
    sale_date = sale_date or datetime.now().strftime("%Y-%m-%d")
    with get_connection() as conn:
        product = conn.execute("""
            SELECT product_id, price, cost, COALESCE(discount, 0) AS discount
            FROM products
            WHERE product_id = ? OR product_name = ? OR subcategory = ?
            LIMIT 1
        """, (product_name, product_name, product_name)).fetchone()
        if not product:
            raise ValueError("Product was not found.")
        stock = conn.execute(
            "SELECT current_stock FROM inventory WHERE product_id = ?",
            (product["product_id"],)
        ).fetchone()
        available = stock["current_stock"] if stock else 0
        if quantity > available:
            raise ValueError(f"Only {available} units are available.")
        revenue = quantity * float(product["price"])
        discount_amount = revenue * float(product["discount"]) / 100
        revenue -= discount_amount
        profit = revenue - quantity * float(product["cost"])
        conn.execute(
            "INSERT INTO sales (product_name, quantity, sale_date) VALUES (?, ?, ?)",
            (product_name, quantity, sale_date)
        )
        conn.execute("""
            INSERT INTO sales_history
                (sale_date, product_id, units_sold, price, cost, discount,
                 promotion_type, revenue, profit)
            VALUES (?, ?, ?, ?, ?, ?, 'No Promotion', ?, ?)
        """, (sale_date, product["product_id"], quantity, product["price"],
              product["cost"], discount_amount, revenue, profit))
        conn.execute("""
            UPDATE inventory
            SET current_stock = current_stock - ?, last_updated=CURRENT_TIMESTAMP
            WHERE product_id = ?
        """, (quantity, product["product_id"]))
        conn.execute("""
            INSERT INTO inventory_transactions
                (product_id, transaction_type, quantity, reference_id)
            VALUES (?, 'SALE', ?, NULL)
        """, (product["product_id"], quantity))


def get_sales():
    with get_connection() as conn:
        rows = conn.execute("""
            SELECT sale_id, sale_date, product_id, units_sold, revenue, profit
            FROM sales_history
            ORDER BY sale_date DESC, sale_id DESC
        """).fetchall()
        return [tuple(row) for row in rows]


def save_payment(transaction_id, customer_id, payment_date, subtotal,
                 discount, total_amount, payment_status, items):
    with get_connection() as conn:
        # Validate all products and stock before writing any payment rows.
        for item in items:
            _, product_id, quantity, price, item_discount = item
            stock_row = conn.execute(
                "SELECT current_stock FROM inventory WHERE product_id = ?",
                (product_id,)
            ).fetchone()
            available = stock_row["current_stock"] if stock_row else 0
            if int(quantity) > available:
                raise ValueError(
                    f"Insufficient stock for {product_id}. Available: {available}."
                )
        conn.execute("""
            INSERT INTO payments
                (transaction_id, customer_id, payment_date, subtotal, discount,
                 total_amount, payment_method, payment_status, qr_token)
            VALUES (?, ?, ?, ?, ?, ?, 'Cash', ?, ?)
        """, (transaction_id, customer_id, payment_date, float(subtotal),
              float(discount), float(total_amount), payment_status, uuid.uuid4().hex))
        for item in items:
            _, product_id, quantity, price, item_discount = item
            line_total = float(price) * int(quantity) - float(item_discount)
            conn.execute("""
                INSERT INTO payment_items
                    (transaction_id, product_id, quantity, price, discount, line_total)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (transaction_id, product_id, int(quantity), float(price),
                  float(item_discount), line_total))
            conn.execute("""
                UPDATE inventory
                SET current_stock = current_stock - ?, last_updated=CURRENT_TIMESTAMP
                WHERE product_id = ?
            """, (int(quantity), product_id))
            conn.execute("""
                INSERT INTO inventory_transactions
                    (product_id, transaction_type, quantity, reference_id)
                VALUES (?, 'PAYMENT', ?, ?)
            """, (product_id, int(quantity), transaction_id))


def get_payment(transaction_id):
    with get_connection() as conn:
        row = conn.execute("""
            SELECT p.transaction_id, p.payment_date, p.subtotal, p.discount,
                   p.total_amount, p.payment_status, c.customer_id,
                   c.customer_name, c.phone, c.email
            FROM payments p
            JOIN customers c ON c.customer_id = p.customer_id
            WHERE p.transaction_id = ?
        """, (transaction_id,)).fetchone()
        return tuple(row) if row else None


def get_payment_items(transaction_id):
    with get_connection() as conn:
        rows = conn.execute("""
            SELECT pi.product_id,
                   COALESCE(NULLIF(p.product_name, ''), NULLIF(p.subcategory, ''),
                            p.product_id) AS product_name,
                   p.category, pi.quantity, pi.price, pi.discount,
                   COALESCE(p.description, '') AS description
            FROM payment_items pi
            JOIN products p ON p.product_id = pi.product_id
            WHERE pi.transaction_id = ?
        """, (transaction_id,)).fetchall()
        return [tuple(row) for row in rows]


def restock_product(product_id, quantity):
    quantity = int(quantity)
    if quantity <= 0:
        raise ValueError("Restock quantity must be greater than zero.")
    with get_connection() as conn:
        exists = conn.execute(
            "SELECT 1 FROM products WHERE product_id = ?", (product_id,)
        ).fetchone()
        if not exists:
            raise ValueError("Product was not found.")
        conn.execute("""
            INSERT INTO inventory (product_id, opening_stock, current_stock, reorder_level)
            VALUES (?, ?, ?, 10)
            ON CONFLICT(product_id) DO UPDATE SET
                current_stock = inventory.current_stock + excluded.current_stock,
                last_updated = CURRENT_TIMESTAMP
        """, (product_id, quantity, quantity))
        conn.execute("""
            INSERT INTO inventory_transactions
                (product_id, transaction_type, quantity, reference_id)
            VALUES (?, 'RESTOCK', ?, 'MANUAL_RESTOCK')
        """, (product_id, quantity))
