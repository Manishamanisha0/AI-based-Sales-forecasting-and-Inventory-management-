import uuid
from datetime import datetime

import pandas as pd
import streamlit as st

from database import (
    create_tables, add_customer, get_customer,
    add_product, get_products, get_product, get_inventory, restock_product,
    add_sale, get_sales, save_payment, get_payment, get_payment_items
)

# QR-code generation is kept inside this file so deployment does not
# depend on importing a separate qr_generator.py module.
import os
import re
from pathlib import Path
from urllib.parse import quote

try:
    import qrcode
    QR_AVAILABLE = True
except ImportError:
    qrcode = None
    QR_AVAILABLE = False


QR_DIR = Path(__file__).resolve().parent / "generated_qr"
QR_DIR.mkdir(parents=True, exist_ok=True)


def _generate_qr_file(value, filename):
    """Create a QR image and return its local file path."""
    if not QR_AVAILABLE:
        raise RuntimeError(
            "QR library is unavailable. Add 'qrcode[pil]' to requirements.txt."
        )

    # Keep generated filenames safe when IDs contain special characters.
    safe_filename = re.sub(r"[^A-Za-z0-9_.-]", "_", str(filename))
    qr_path = QR_DIR / safe_filename
    qrcode.make(str(value)).save(qr_path)
    return str(qr_path)


def generate_payment_qr(transaction_id, base_url):
    receipt_url = f"{base_url}/?receipt={quote(str(transaction_id))}"
    filename = f"payment_{transaction_id}.png"
    return _generate_qr_file(receipt_url, filename), receipt_url


def generate_product_qr(product_id, base_url):
    product_url = f"{base_url}/?product={quote(str(product_id))}"
    filename = f"product_{product_id}.png"
    return _generate_qr_file(product_url, filename), product_url


st.set_page_config(
    page_title="Sales & Inventory Management",
    page_icon="📦",
    layout="wide"
)

# Create/migrate tables without deleting existing sales or products.
create_tables()

BASE_URL = os.environ.get("RENDER_EXTERNAL_URL", "http://localhost:8501").rstrip("/")

st.title("📦 Sales Forecasting and Inventory Management")

menu = st.sidebar.radio(
    "Select Module",
    [
        "Dashboard",
        "Add Customer",
        "Add Product",
        "Update Stock",
        "Create Payment",
        "Customer Receipt",
        "Product Details",
        "Generate Product QR",
        "Sales & Forecast"
    ]
)


def product_frame():
    rows = get_products()
    return pd.DataFrame(
        rows,
        columns=[
            "Product ID", "Product Name", "Category", "Price",
            "Stock", "Discount (%)", "Description"
        ]
    )


if menu == "Dashboard":
    st.header("📊 Dashboard")
    st.info(
        "Manage products, inventory, customer payments and QR access. "
        "Historical sales data is retained in the database."
    )

    df = product_frame()
    inventory = get_inventory()

    col1, col2, col3 = st.columns(3)
    col1.metric("Total Products", len(df))
    col2.metric("Total Available Stock", sum(int(r[3] or 0) for r in inventory))
    low_stock = sum(1 for r in inventory if int(r[3] or 0) <= 10)
    col3.metric("Products at / below 10 units", low_stock)

    st.subheader("Product Inventory")
    if not df.empty:
        st.dataframe(df, use_container_width=True, hide_index=True)
    else:
        st.info("No products found.")

    sales = get_sales()
    if sales:
        sales_df = pd.DataFrame(
            sales,
            columns=["Sale ID", "Sale Date", "Product ID", "Units Sold", "Revenue", "Profit"]
        )
        st.subheader("Latest Historical Sales")
        st.dataframe(sales_df.head(20), use_container_width=True, hide_index=True)
    else:
        st.info("No sales-history records found.")


elif menu == "Add Customer":
    st.header("👤 Add Customer")
    with st.form("add_customer_form"):
        customer_id = st.text_input("Customer ID", placeholder="CUST001")
        customer_name = st.text_input("Customer Name")
        phone = st.text_input("Phone Number")
        email = st.text_input("Email")
        submitted = st.form_submit_button("Save Customer")

    if submitted:
        if not customer_id.strip() or not customer_name.strip():
            st.error("Customer ID and Customer Name are required.")
        else:
            try:
                add_customer(customer_id, customer_name, phone, email)
                st.success("Customer saved successfully.")
            except Exception as exc:
                st.error(f"Could not save customer: {exc}")


elif menu == "Add Product":
    st.header("📦 Add Product")
    with st.form("add_product_form"):
        product_id = st.text_input("Product ID", placeholder="PROD001")
        product_name = st.text_input("Product Name")
        category = st.text_input("Category")
        price = st.number_input("Selling Price (₹)", min_value=0.0, step=1.0)
        stock = st.number_input("Opening Stock", min_value=0, step=1)
        discount = st.number_input(
            "Discount (%)", min_value=0.0, max_value=100.0, step=1.0
        )
        description = st.text_area("Product Description")
        submitted = st.form_submit_button("Save Product")

    if submitted:
        if not product_id.strip() or not product_name.strip():
            st.error("Product ID and Product Name are required.")
        else:
            try:
                add_product(
                    product_id, product_name, category, price,
                    int(stock), discount, description
                )
                st.success("Product added successfully.")
            except Exception as exc:
                st.error(f"Could not add product: {exc}")


elif menu == "Update Stock":
    st.header("📦 Update / Restock Inventory")
    products = get_products()
    if not products:
        st.info("No products are available.")
    else:
        product_map = {p[0]: p[1] for p in products}
        selected_product = st.selectbox(
            "Select Product", list(product_map.keys()),
            format_func=lambda key: f"{product_map[key]} ({key})"
        )
        current_product = get_product(selected_product)
        st.write(f"**Current stock:** {current_product[4]}")
        add_quantity = st.number_input("Quantity to add", min_value=1, step=1)
        if st.button("Update Stock"):
            try:
                restock_product(selected_product, int(add_quantity))
                st.success("Inventory updated successfully.")
                st.rerun()
            except Exception as exc:
                st.error(f"Could not update stock: {exc}")


elif menu == "Create Payment":
    st.header("💳 Create Customer Payment")
    products = get_products()

    if not products:
        st.warning("No products are available.")
    else:
        customer_id = st.text_input("Customer ID", placeholder="CUST001")
        product_map = {p[0]: p[1] for p in products}
        selected_product = st.selectbox(
            "Select Product", list(product_map.keys()),
            format_func=lambda key: f"{product_map[key]} ({key})"
        )
        quantity = st.number_input("Quantity", min_value=1, step=1)

        if st.button("Calculate Payment"):
            product = get_product(selected_product)
            if not customer_id.strip():
                st.error("Enter the customer ID.")
            elif product is None:
                st.error("Product not found.")
            elif int(quantity) > int(product[4]):
                st.error(f"Only {product[4]} units are available.")
            else:
                subtotal = float(product[3]) * int(quantity)
                discount_amount = subtotal * float(product[5]) / 100.0
                st.session_state["payment_data"] = {
                    "customer_id": customer_id.strip(),
                    "product_id": product[0],
                    "product_name": product[1],
                    "quantity": int(quantity),
                    "price": float(product[3]),
                    "subtotal": subtotal,
                    "discount": discount_amount,
                    "total_amount": subtotal - discount_amount
                }

        payment_data = st.session_state.get("payment_data")
        if payment_data:
            st.subheader("Payment Summary")
            st.write(f"**Product:** {payment_data['product_name']}")
            st.write(f"**Quantity:** {payment_data['quantity']}")
            st.write(f"**Subtotal:** ₹{payment_data['subtotal']:.2f}")
            st.write(f"**Discount:** ₹{payment_data['discount']:.2f}")
            st.write(f"**Final Amount:** ₹{payment_data['total_amount']:.2f}")

            if st.button("Confirm Payment"):
                try:
                    customer = get_customer(payment_data["customer_id"])
                    if not customer:
                        st.error("Customer not found. Add the customer first.")
                    else:
                        transaction_id = (
                            "TXN" + datetime.now().strftime("%Y%m%d%H%M%S")
                            + uuid.uuid4().hex[:4].upper()
                        )
                        payment_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        items = [(
                            transaction_id,
                            payment_data["product_id"],
                            payment_data["quantity"],
                            payment_data["price"],
                            payment_data["discount"]
                        )]
                        save_payment(
                            transaction_id, payment_data["customer_id"],
                            payment_date, payment_data["subtotal"],
                            payment_data["discount"], payment_data["total_amount"],
                            "Paid", items
                        )
                        st.success(f"Payment saved. Transaction ID: {transaction_id}")
                        if QR_AVAILABLE:
                            try:
                                qr_path, receipt_url = generate_payment_qr(
                                    transaction_id, BASE_URL
                                )
                                st.write(f"Receipt URL: {receipt_url}")
                                st.image(qr_path, caption="Payment QR", width=250)
                                with open(qr_path, "rb") as qr_file:
                                    st.download_button(
                                        "Download Payment QR", qr_file,
                                        file_name=f"{transaction_id}.png",
                                        mime="image/png"
                                    )
                            except Exception as qr_exc:
                                st.warning(f"Payment saved, but QR generation failed: {qr_exc}")
                        else:
                            st.info("QR generator module is not installed; payment was saved without a QR.")
                        st.session_state.pop("payment_data", None)
                except Exception as exc:
                    st.error(f"Could not complete payment: {exc}")


elif menu == "Customer Receipt":
    st.header("🧾 Customer Payment Receipt")
    transaction_id = st.text_input("Enter Transaction ID")
    if st.button("View Receipt"):
        payment = get_payment(transaction_id.strip())
        if not payment:
            st.error("Transaction not found.")
        else:
            st.success("Payment found.")
            st.subheader("Customer Details")
            st.write(f"**Customer ID:** {payment[6]}")
            st.write(f"**Customer Name:** {payment[7]}")
            st.write(f"**Phone:** {payment[8] or '-'}")
            st.write(f"**Email:** {payment[9] or '-'}")
            st.subheader("Payment Details")
            st.write(f"**Transaction ID:** {payment[0]}")
            st.write(f"**Payment Date:** {payment[1]}")
            st.write(f"**Subtotal:** ₹{payment[2]:.2f}")
            st.write(f"**Discount:** ₹{payment[3]:.2f}")
            st.write(f"**Total Amount:** ₹{payment[4]:.2f}")
            st.write(f"**Payment Status:** {payment[5]}")
            items = get_payment_items(transaction_id.strip())
            if items:
                items_df = pd.DataFrame(
                    items,
                    columns=[
                        "Product ID", "Product Name", "Category",
                        "Quantity", "Price", "Discount", "Description"
                    ]
                )
                st.subheader("Purchased Products")
                st.dataframe(items_df, use_container_width=True, hide_index=True)


elif menu == "Product Details":
    st.header("🔍 Product Details")
    product_id = st.text_input("Enter Product ID")
    if st.button("View Product"):
        product = get_product(product_id.strip())
        if not product:
            st.error("Product not found.")
        else:
            st.subheader(product[1])
            st.write(f"**Product ID:** {product[0]}")
            st.write(f"**Category:** {product[2]}")
            st.write(f"**Price:** ₹{product[3]:.2f}")
            st.write(f"**Available Stock:** {product[4]}")
            st.write(f"**Discount:** {product[5]}%")
            st.write(f"**Description:** {product[6] or '-'}")


elif menu == "Generate Product QR":
    st.header("🏷️ Generate Product QR Code")
    products = get_products()
    if not products:
        st.warning("No products are available.")
    elif not QR_AVAILABLE:
        st.error("The qr_generator.py module is missing or could not be imported.")
    else:
        product_map = {p[0]: p[1] for p in products}
        selected_product = st.selectbox(
            "Select Product", list(product_map.keys()),
            format_func=lambda key: f"{product_map[key]} ({key})"
        )
        if st.button("Generate Product QR"):
            try:
                qr_path, product_url = generate_product_qr(selected_product, BASE_URL)
                st.success("Product QR generated.")
                st.write(f"Product URL: {product_url}")
                st.image(qr_path, caption="Product QR", width=250)
                with open(qr_path, "rb") as qr_file:
                    st.download_button(
                        "Download Product QR", qr_file,
                        file_name=f"product_{selected_product}.png",
                        mime="image/png"
                    )
            except Exception as exc:
                st.error(f"QR generation failed: {exc}")


elif menu == "Sales & Forecast":
    st.header("📈 Sales History and Forecast")
    history = get_sales()
    if not history:
        st.info("No sales history is available to forecast.")
    else:
        history_df = pd.DataFrame(
            history,
            columns=["Sale ID", "Sale Date", "Product ID", "Units Sold", "Revenue", "Profit"]
        )
        history_df["Sale Date"] = pd.to_datetime(history_df["Sale Date"], errors="coerce")
        history_df = history_df.dropna(subset=["Sale Date"])
        st.subheader("Historical Sales")
        st.dataframe(history_df.head(500), use_container_width=True, hide_index=True)

        if not history_df.empty:
            daily = (
                history_df.groupby("Sale Date", as_index=False)
                .agg(Units_Sold=("Units Sold", "sum"), Revenue=("Revenue", "sum"))
                .sort_values("Sale Date")
            )
            st.subheader("Daily Units Sold")
            st.line_chart(daily.set_index("Sale Date")["Units_Sold"])
            st.subheader("Simple 7-day baseline forecast")
            average_units = float(daily.tail(7)["Units_Sold"].mean())
            forecast_dates = pd.date_range(
                daily["Sale Date"].max() + pd.Timedelta(days=1), periods=7, freq="D"
            )
            forecast_df = pd.DataFrame({
                "Date": forecast_dates,
                "Forecast Units": [round(average_units, 2)] * 7
            })
            st.caption(
                "This is a simple baseline using the average units sold over the "
                "latest seven recorded days, not a trained machine-learning model."
            )
            st.dataframe(forecast_df, use_container_width=True, hide_index=True)
