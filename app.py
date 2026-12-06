
from flask import Flask, render_template, request, redirect, session
from db import get_db_connection
from werkzeug.security import check_password_hash

import calendar
from datetime import date
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

app = Flask(__name__)
app.secret_key = "newspaper_billing_dev_secret_change_later"


# ==========================================
# CHECK OWNER LOGIN
# ==========================================

def owner_required():
    return "owner_id" in session


# ==========================================
# HOME
# ==========================================

@app.route("/")
def home():
    if owner_required():
        return redirect("/dashboard")

    return render_template("login.html")


# ==========================================
# OWNER LOGIN
# ==========================================

@app.route("/login", methods=["POST"])
def login():

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")

    if not username or not password:
        return "Please enter username and password!"

    connection = get_db_connection()

    if not connection:
        return "Database Connection Failed!"

    cursor = connection.cursor()

    try:
        cursor.execute("""
            SELECT owner_id, owner_name, password_hash
            FROM owners
            WHERE username = %s
        """, (username,))

        owner = cursor.fetchone()

    finally:
        cursor.close()
        connection.close()

    if owner and check_password_hash(owner[2], password):
        session.clear()
        session["owner_id"] = owner[0]
        session["owner_name"] = owner[1]
        return redirect("/dashboard")

    return "Invalid username or password!"


# ==========================================
# DASHBOARD
# ==========================================

@app.route("/dashboard")
def dashboard():

    if not owner_required():
        return redirect("/")

    connection = get_db_connection()

    if not connection:
        return "Database Connection Failed!"

    cursor = connection.cursor()

    try:
        cursor.execute("SELECT COUNT(*) FROM customers")
        total_customers = cursor.fetchone()[0]

        cursor.execute("""
            SELECT COUNT(*)
            FROM newspapers
            WHERE status = 'Active'
        """)
        total_newspapers = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM areas")
        total_areas = cursor.fetchone()[0]

        cursor.execute("""
            SELECT COALESCE(SUM(amount_paid), 0)
            FROM payments
            WHERE YEAR(payment_date) = YEAR(CURDATE())
              AND MONTH(payment_date) = MONTH(CURDATE())
        """)
        monthly_collection = cursor.fetchone()[0] or 0

        cursor.execute("""
            SELECT COALESCE(SUM(balance_amount), 0)
            FROM monthly_bills
            WHERE balance_amount > 0
        """)
        pending_amount = cursor.fetchone()[0] or 0

    finally:
        cursor.close()
        connection.close()

    return render_template(
        "dashboard.html",
        owner_name=session["owner_name"],
        total_customers=total_customers,
        total_newspapers=total_newspapers,
        total_areas=total_areas,
        monthly_collection=monthly_collection,
        pending_amount=pending_amount
    )


# ==========================================
# ADD CUSTOMER
# ==========================================

@app.route("/add_customer", methods=["GET", "POST"])
def add_customer():

    if not owner_required():
        return redirect("/")

    connection = get_db_connection()

    if not connection:
        return "Database Connection Failed!"

    cursor = connection.cursor()

    if request.method == "POST":

        customer_name = request.form.get("customer_name", "").strip()
        mobile_number = request.form.get("mobile_number", "").strip()
        address = request.form.get("address", "").strip()
        area_id = request.form.get("area_id")
        joining_date = request.form.get("joining_date")

        selected_newspapers = list(set(
            request.form.getlist("newspapers")
        ))

        if not all([
            customer_name,
            mobile_number,
            address,
            area_id,
            joining_date
        ]):
            cursor.close()
            connection.close()
            return "Please fill all customer details!"

        if not selected_newspapers:
            cursor.close()
            connection.close()
            return "Please select at least one newspaper!"

        try:
            total = Decimal("0.00")
            newspaper_prices = []

            for newspaper_id in selected_newspapers:

                cursor.execute("""
                    SELECT monthly_price
                    FROM newspapers
                    WHERE newspaper_id = %s
                    AND status = 'Active'
                """, (newspaper_id,))

                result = cursor.fetchone()

                if not result:
                    raise ValueError("Invalid newspaper selected!")

                price = Decimal(str(result[0]))
                total += price

                newspaper_prices.append((
                    int(newspaper_id),
                    price
                ))

            cursor.execute("""
                INSERT INTO customers
                (
                    customer_name,
                    mobile_number,
                    address,
                    area_id,
                    monthly_rate,
                    joining_date,
                    status
                )
                VALUES (%s, %s, %s, %s, %s, %s, 'Active')
            """, (
                customer_name,
                mobile_number,
                address,
                area_id,
                total,
                joining_date
            ))

            customer_id = cursor.lastrowid

            for newspaper_id, price in newspaper_prices:

                cursor.execute("""
                    INSERT INTO customer_newspapers
                    (
                        customer_id,
                        newspaper_id,
                        monthly_price,
                        start_date,
                        status
                    )
                    VALUES (%s, %s, %s, %s, 'Active')
                """, (
                    customer_id,
                    newspaper_id,
                    price,
                    joining_date
                ))

            connection.commit()

        except Exception as e:
            connection.rollback()
            cursor.close()
            connection.close()
            return f"Error adding customer: {e}"

        cursor.close()
        connection.close()

        return redirect("/customers")

    try:
        cursor.execute("""
            SELECT area_id, area_name
            FROM areas
            ORDER BY area_name
        """)
        areas = cursor.fetchall()

        cursor.execute("""
            SELECT newspaper_id, newspaper_name, monthly_price
            FROM newspapers
            WHERE status = 'Active'
            ORDER BY newspaper_name
        """)
        newspapers = cursor.fetchall()

    finally:
        cursor.close()
        connection.close()

    return render_template(
        "add_customer.html",
        areas=areas,
        newspapers=newspapers
    )


# ==========================================
# VIEW CUSTOMERS
# ==========================================

@app.route("/customers")
def customers():

    if not owner_required():
        return redirect("/")

    connection = get_db_connection()

    if not connection:
        return "Database Connection Failed!"

    cursor = connection.cursor()

    try:
        cursor.execute("""
            SELECT
                c.customer_id,
                c.customer_name,
                c.mobile_number,
                c.address,
                a.area_name,
                c.monthly_rate,
                c.joining_date,
                c.status
            FROM customers c
            LEFT JOIN areas a
                ON c.area_id = a.area_id
            ORDER BY c.customer_id DESC
        """)

        customer_list = cursor.fetchall()

    finally:
        cursor.close()
        connection.close()

    return render_template(
        "customers.html",
        customers=customer_list
    )


# ==========================================
# EDIT CUSTOMER
# ==========================================

@app.route("/edit_customer/<int:customer_id>", methods=["GET", "POST"])
def edit_customer(customer_id):

    if not owner_required():
        return redirect("/")

    connection = get_db_connection()

    if not connection:
        return "Database Connection Failed!"

    cursor = connection.cursor()

    try:

        if request.method == "POST":

            customer_name = request.form.get("customer_name", "").strip()
            mobile_number = request.form.get("mobile_number", "").strip()
            address = request.form.get("address", "").strip()
            area_id = request.form.get("area_id")
            joining_date = request.form.get("joining_date")

            selected_newspapers = list(set(
                request.form.getlist("newspapers")
            ))

            if not all([
                customer_name,
                mobile_number,
                address,
                area_id,
                joining_date
            ]):
                raise ValueError("Please fill all customer details!")

            if not selected_newspapers:
                raise ValueError("Please select at least one newspaper!")

            cursor.execute("""
                SELECT customer_id
                FROM customers
                WHERE customer_id = %s
            """, (customer_id,))

            if not cursor.fetchone():
                raise ValueError("Customer not found!")

            total = Decimal("0.00")
            newspaper_prices = []

            for newspaper_id in selected_newspapers:

                cursor.execute("""
                    SELECT monthly_price
                    FROM newspapers
                    WHERE newspaper_id = %s
                    AND status = 'Active'
                """, (newspaper_id,))

                result = cursor.fetchone()

                if not result:
                    raise ValueError("Invalid newspaper selected!")

                price = Decimal(str(result[0]))
                total += price

                newspaper_prices.append((
                    int(newspaper_id),
                    price
                ))

            cursor.execute("""
                UPDATE customers
                SET customer_name = %s,
                    mobile_number = %s,
                    address = %s,
                    area_id = %s,
                    monthly_rate = %s,
                    joining_date = %s
                WHERE customer_id = %s
            """, (
                customer_name,
                mobile_number,
                address,
                area_id,
                total,
                joining_date,
                customer_id
            ))

            cursor.execute("""
                SELECT newspaper_id, monthly_price
                FROM customer_newspapers
                WHERE customer_id = %s
                AND status = 'Active'
            """, (customer_id,))

            existing_subscriptions = {
                row[0]: row[1]
                for row in cursor.fetchall()
            }

            selected_ids = {
                newspaper_id
                for newspaper_id, price in newspaper_prices
            }

            for newspaper_id in existing_subscriptions:

                if newspaper_id not in selected_ids:

                    cursor.execute("""
                        UPDATE customer_newspapers
                        SET status = 'Inactive',
                            end_date = CURDATE()
                        WHERE customer_id = %s
                        AND newspaper_id = %s
                        AND status = 'Active'
                    """, (
                        customer_id,
                        newspaper_id
                    ))

            for newspaper_id, price in newspaper_prices:

                if newspaper_id in existing_subscriptions:

                    cursor.execute("""
                        UPDATE customer_newspapers
                        SET monthly_price = %s
                        WHERE customer_id = %s
                        AND newspaper_id = %s
                        AND status = 'Active'
                    """, (
                        price,
                        customer_id,
                        newspaper_id
                    ))

                else:

                    cursor.execute("""
                        SELECT id
                        FROM customer_newspapers
                        WHERE customer_id = %s
                        AND newspaper_id = %s
                        AND start_date = %s
                    """, (
                        customer_id,
                        newspaper_id,
                        joining_date
                    ))

                    previous_record = cursor.fetchone()

                    if previous_record:

                        cursor.execute("""
                            UPDATE customer_newspapers
                            SET monthly_price = %s,
                                status = 'Active',
                                end_date = NULL
                            WHERE id = %s
                        """, (
                            price,
                            previous_record[0]
                        ))

                    else:

                        cursor.execute("""
                            INSERT INTO customer_newspapers
                            (
                                customer_id,
                                newspaper_id,
                                monthly_price,
                                start_date,
                                status
                            )
                            VALUES (%s, %s, %s, %s, 'Active')
                        """, (
                            customer_id,
                            newspaper_id,
                            price,
                            joining_date
                        ))

            connection.commit()
            return redirect("/customers")

        cursor.execute("""
            SELECT
                customer_id,
                customer_name,
                mobile_number,
                address,
                area_id,
                monthly_rate,
                joining_date,
                status
            FROM customers
            WHERE customer_id = %s
        """, (customer_id,))

        customer = cursor.fetchone()

        if not customer:
            return "Customer not found!"

        cursor.execute("""
            SELECT area_id, area_name
            FROM areas
            ORDER BY area_name
        """)
        areas = cursor.fetchall()

        cursor.execute("""
            SELECT newspaper_id, newspaper_name, monthly_price
            FROM newspapers
            WHERE status = 'Active'
            ORDER BY newspaper_name
        """)
        newspapers = cursor.fetchall()

        cursor.execute("""
            SELECT newspaper_id
            FROM customer_newspapers
            WHERE customer_id = %s
            AND status = 'Active'
        """, (customer_id,))

        selected_newspapers = [
            row[0] for row in cursor.fetchall()
        ]

    except ValueError as e:
        connection.rollback()
        return str(e)

    except Exception as e:
        connection.rollback()
        return f"Error editing customer: {e}"

    finally:
        cursor.close()
        connection.close()

    return render_template(
        "edit_customer.html",
        customer=customer,
        areas=areas,
        newspapers=newspapers,
        selected_newspapers=selected_newspapers
    )


# ==========================================
# ACTIVATE / DEACTIVATE CUSTOMER
# ==========================================

@app.route("/toggle_customer/<int:customer_id>", methods=["POST"])
def toggle_customer(customer_id):

    if not owner_required():
        return redirect("/")

    connection = get_db_connection()

    if not connection:
        return "Database Connection Failed!"

    cursor = connection.cursor()

    try:
        cursor.execute("""
            UPDATE customers
            SET status = CASE
                WHEN status = 'Active' THEN 'Inactive'
                ELSE 'Active'
            END
            WHERE customer_id = %s
        """, (customer_id,))

        connection.commit()

        if cursor.rowcount == 0:
            return "Customer not found!"

    except Exception as e:
        connection.rollback()
        return f"Error updating customer status: {e}"

    finally:
        cursor.close()
        connection.close()

    return redirect("/customers")


# ==========================================
# DELIVERY AREAS
# ==========================================

@app.route("/areas", methods=["GET", "POST"])
def areas():

    if not owner_required():
        return redirect("/")

    connection = get_db_connection()

    if not connection:
        return "Database Connection Failed!"

    cursor = connection.cursor()
    message = ""

    try:

        if request.method == "POST":

            area_name = request.form.get("area_name", "").strip()
            description = request.form.get("description", "").strip()

            if not area_name:
                message = "Please enter an area name."

            else:
                cursor.execute("""
                    INSERT INTO areas (area_name, description)
                    VALUES (%s, %s)
                """, (
                    area_name,
                    description or None
                ))

                connection.commit()
                message = "Delivery area added successfully!"

        cursor.execute("""
            SELECT area_id, area_name, description, created_at
            FROM areas
            ORDER BY area_id DESC
        """)

        area_list = cursor.fetchall()

    except Exception as e:
        connection.rollback()
        message = f"Error managing areas: {e}"
        area_list = []

    finally:
        cursor.close()
        connection.close()

    return render_template(
        "areas.html",
        areas=area_list,
        message=message
    )


# ==========================================
# EDIT DELIVERY AREA
# ==========================================

@app.route("/edit_area/<int:area_id>", methods=["GET", "POST"])
def edit_area(area_id):

    if not owner_required():
        return redirect("/")

    connection = get_db_connection()

    if not connection:
        return "Database Connection Failed!"

    cursor = connection.cursor()

    try:

        if request.method == "POST":

            area_name = request.form.get("area_name", "").strip()
            description = request.form.get("description", "").strip()

            if not area_name:
                return "Area name cannot be empty!"

            cursor.execute("""
                UPDATE areas
                SET area_name = %s,
                    description = %s
                WHERE area_id = %s
            """, (
                area_name,
                description or None,
                area_id
            ))

            if cursor.rowcount == 0:

                cursor.execute("""
                    SELECT area_id
                    FROM areas
                    WHERE area_id = %s
                """, (area_id,))

                if not cursor.fetchone():
                    return "Delivery area not found!"

            connection.commit()
            return redirect("/areas")

        cursor.execute("""
            SELECT area_id, area_name, description
            FROM areas
            WHERE area_id = %s
        """, (area_id,))

        area = cursor.fetchone()

        if not area:
            return "Delivery area not found!"

    except Exception as e:
        connection.rollback()
        return f"Error editing area: {e}"

    finally:
        cursor.close()
        connection.close()

    return render_template(
        "edit_area.html",
        area=area
    )


# ==========================================
# NEWSPAPER MANAGEMENT
# ==========================================

@app.route("/newspapers", methods=["GET", "POST"])
def newspapers():

    if not owner_required():
        return redirect("/")

    connection = get_db_connection()

    if not connection:
        return "Database Connection Failed!"

    cursor = connection.cursor()
    message = ""

    try:

        if request.method == "POST":

            newspaper_name = request.form.get("newspaper_name", "").strip()
            monthly_price = request.form.get("monthly_price", "")

            try:
                monthly_price = Decimal(monthly_price)

                if (
                    not monthly_price.is_finite()
                    or not newspaper_name
                    or monthly_price <= 0
                ):
                    raise ValueError(
                        "Enter a valid newspaper name and price."
                    )

                cursor.execute("""
                    INSERT INTO newspapers
                    (newspaper_name, monthly_price, status)
                    VALUES (%s, %s, 'Active')
                """, (
                    newspaper_name,
                    monthly_price
                ))

                connection.commit()
                message = "Newspaper added successfully!"

            except (ValueError, InvalidOperation) as e:
                connection.rollback()
                message = str(e)

        cursor.execute("""
            SELECT newspaper_id, newspaper_name, monthly_price, status
            FROM newspapers
            ORDER BY newspaper_name
        """)

        newspaper_list = cursor.fetchall()

    except Exception as e:
        connection.rollback()
        message = f"Error managing newspapers: {e}"
        newspaper_list = []

    finally:
        cursor.close()
        connection.close()

    return render_template(
        "newspapers.html",
        newspapers=newspaper_list,
        message=message
    )


# ==========================================
# EDIT NEWSPAPER
# ==========================================

@app.route("/edit_newspaper/<int:newspaper_id>", methods=["GET", "POST"])
def edit_newspaper(newspaper_id):

    if not owner_required():
        return redirect("/")

    connection = get_db_connection()

    if not connection:
        return "Database Connection Failed!"

    cursor = connection.cursor()

    try:

        if request.method == "POST":

            newspaper_name = request.form.get("newspaper_name", "").strip()
            monthly_price = request.form.get("monthly_price", "").strip()
            status = request.form.get("status", "").strip()

            try:
                monthly_price = Decimal(monthly_price)

                if (
                    not monthly_price.is_finite()
                    or not newspaper_name
                    or monthly_price <= 0
                ):
                    raise ValueError(
                        "Enter a valid newspaper name and price."
                    )

                if status not in ["Active", "Inactive"]:
                    raise ValueError("Invalid newspaper status.")

            except (ValueError, InvalidOperation) as e:
                return str(e)

            cursor.execute("""
                UPDATE newspapers
                SET newspaper_name = %s,
                    monthly_price = %s,
                    status = %s
                WHERE newspaper_id = %s
            """, (
                newspaper_name,
                monthly_price,
                status,
                newspaper_id
            ))

            if cursor.rowcount == 0:

                cursor.execute("""
                    SELECT newspaper_id
                    FROM newspapers
                    WHERE newspaper_id = %s
                """, (newspaper_id,))

                if not cursor.fetchone():
                    return "Newspaper not found!"

            connection.commit()
            return redirect("/newspapers")

        cursor.execute("""
            SELECT newspaper_id, newspaper_name, monthly_price, status
            FROM newspapers
            WHERE newspaper_id = %s
        """, (newspaper_id,))

        newspaper = cursor.fetchone()

        if not newspaper:
            return "Newspaper not found!"

    except Exception as e:
        connection.rollback()
        return f"Error editing newspaper: {e}"

    finally:
        cursor.close()
        connection.close()

    return render_template(
        "edit_newspaper.html",
        newspaper=newspaper
    )


# ==========================================
# MONTHLY BILLING
# ==========================================

@app.route("/billing")
@app.route("/monthly_billing")
def billing():

    if not owner_required():
        return redirect("/")

    connection = get_db_connection()

    if not connection:
        return "Database Connection Failed!"

    cursor = connection.cursor()

    try:
        cursor.execute("""
            SELECT
                mb.bill_id,
                c.customer_name,
                mb.bill_month,
                mb.bill_year,
                mb.total_amount,
                mb.amount_paid,
                mb.balance_amount
            FROM monthly_bills mb
            JOIN customers c
                ON mb.customer_id = c.customer_id
            ORDER BY
                mb.bill_year DESC,
                mb.bill_month DESC,
                mb.bill_id DESC
        """)

        bills = cursor.fetchall()

    except Exception as e:
        return f"Error loading bills: {e}"

    finally:
        cursor.close()
        connection.close()

    message = request.args.get("message", "")

    return render_template(
        "billing.html",
        bills=bills,
        message=message
    )


# ==========================================
# GENERATE MONTHLY BILLS
# ==========================================

@app.route("/generate_bills", methods=["POST"])
def generate_bills():

    if not owner_required():
        return redirect("/")

    billing_month = request.form.get(
        "billing_month", ""
    ).strip()

    try:
        selected_date = date.fromisoformat(
            billing_month + "-01"
        )

        bill_month = selected_date.month
        bill_year = selected_date.year

        first_day = date(bill_year, bill_month, 1)

        last_day_number = calendar.monthrange(
            bill_year,
            bill_month
        )[1]

        last_day = date(
            bill_year,
            bill_month,
            last_day_number
        )

    except (ValueError, TypeError):
        return redirect(
            "/billing?" + urlencode({
                "message": "Please select a valid billing month."
            })
        )

    today = date.today()

    if first_day > today:
        return redirect(
            "/billing?" + urlencode({
                "message": "Future month bills cannot be generated."
            })
        )

    connection = get_db_connection()

    if not connection:
        return "Database Connection Failed!"

    cursor = connection.cursor()

    generated_count = 0
    skipped_count = 0

    try:
        cursor.execute("""
            SELECT
                cn.customer_id,
                SUM(cn.monthly_price)
            FROM customer_newspapers cn
            JOIN customers c
                ON cn.customer_id = c.customer_id
            WHERE c.status = 'Active'
              AND cn.start_date <= %s
              AND (
                    cn.end_date IS NULL
                    OR cn.end_date >= %s
                  )
            GROUP BY cn.customer_id
        """, (
            last_day,
            first_day
        ))

        subscriptions = cursor.fetchall()

        for customer_id, current_amount in subscriptions:

            current_amount = Decimal(
                str(current_amount or 0)
            ).quantize(Decimal("0.01"))

            if current_amount <= 0:
                skipped_count += 1
                continue

            cursor.execute("""
                SELECT bill_id
                FROM monthly_bills
                WHERE customer_id = %s
                  AND bill_month = %s
                  AND bill_year = %s
            """, (
                customer_id,
                bill_month,
                bill_year
            ))

            if cursor.fetchone():
                skipped_count += 1
                continue

            cursor.execute("""
                SELECT bill_id
                FROM monthly_bills
                WHERE customer_id = %s
                  AND (
                        bill_year > %s
                        OR (
                            bill_year = %s
                            AND bill_month > %s
                        )
                      )
                LIMIT 1
            """, (
                customer_id,
                bill_year,
                bill_year,
                bill_month
            ))

            if cursor.fetchone():
                skipped_count += 1
                continue

            cursor.execute("""
                SELECT balance_amount
                FROM monthly_bills
                WHERE customer_id = %s
                  AND (
                        bill_year < %s
                        OR (
                            bill_year = %s
                            AND bill_month < %s
                        )
                      )
                ORDER BY
                    bill_year DESC,
                    bill_month DESC
                LIMIT 1
            """, (
                customer_id,
                bill_year,
                bill_year,
                bill_month
            ))

            previous_bill = cursor.fetchone()

            previous_balance = (
                Decimal(str(previous_bill[0] or 0))
                if previous_bill
                else Decimal("0.00")
            )

            total_amount = (
                current_amount + previous_balance
            ).quantize(Decimal("0.01"))

            cursor.execute("""
                INSERT INTO monthly_bills
                (
                    customer_id,
                    bill_month,
                    bill_year,
                    current_amount,
                    previous_balance,
                    total_amount,
                    amount_paid,
                    balance_amount,
                    bill_date
                )
                VALUES (
                    %s, %s, %s, %s, %s,
                    %s, 0.00, %s, %s
                )
            """, (
                customer_id,
                bill_month,
                bill_year,
                current_amount,
                previous_balance,
                total_amount,
                total_amount,
                today
            ))

            generated_count += 1

        connection.commit()

        message = (
            f"Generated {generated_count} bills successfully. "
            f"{skipped_count} customers skipped."
        )

    except Exception as e:
        connection.rollback()
        return f"Error generating monthly bills: {e}"

    finally:
        cursor.close()
        connection.close()

    return redirect(
        "/billing?" + urlencode({
            "message": message
        })
    )


# ==========================================
# BILL DETAILS
# ==========================================

@app.route("/bill_details/<int:bill_id>")
def bill_details(bill_id):

    if not owner_required():
        return redirect("/")

    connection = get_db_connection()

    if not connection:
        return "Database Connection Failed!"

    cursor = connection.cursor()

    try:
        cursor.execute("""
            SELECT
                mb.bill_id,
                mb.customer_id,
                c.customer_name,
                c.mobile_number,
                c.address,
                mb.bill_month,
                mb.bill_year,
                mb.current_amount,
                mb.previous_balance,
                mb.total_amount,
                mb.amount_paid,
                mb.balance_amount,
                mb.bill_date
            FROM monthly_bills mb
            JOIN customers c
                ON mb.customer_id = c.customer_id
            WHERE mb.bill_id = %s
        """, (bill_id,))

        bill = cursor.fetchone()

        if not bill:
            return "Bill not found!"

        cursor.execute("""
            SELECT
                payment_id,
                amount_paid,
                payment_date,
                payment_method,
                notes
            FROM payments
            WHERE bill_id = %s
            ORDER BY payment_date DESC, payment_id DESC
        """, (bill_id,))

        payments = cursor.fetchall()

    except Exception as e:
        return f"Error loading bill details: {e}"

    finally:
        cursor.close()
        connection.close()

    return render_template(
        "bill_details.html",
        bill=bill,
        payments=payments,
        today=date.today().isoformat()
    )


# ==========================================
# RECORD PAYMENT
# ==========================================

@app.route("/record_payment/<int:bill_id>", methods=["POST"])
def record_payment(bill_id):

    if not owner_required():
        return redirect("/")

    amount_input = request.form.get(
        "amount_paid", ""
    ).strip()

    payment_method = request.form.get(
        "payment_method", ""
    ).strip()

    payment_date = request.form.get(
        "payment_date", ""
    ).strip()

    notes = request.form.get(
        "notes", ""
    ).strip()

    try:
        amount = Decimal(amount_input)

        if not amount.is_finite() or amount <= 0:
            raise ValueError()

        if amount.as_tuple().exponent < -2:
            raise ValueError()

        amount = amount.quantize(Decimal("0.01"))

    except (InvalidOperation, ValueError):
        return redirect(
            f"/bill_details/{bill_id}?" + urlencode({
                "message": "Please enter a valid payment amount."
            })
        )

    allowed_methods = [
        "Cash",
        "UPI",
        "Bank Transfer",
        "Other"
    ]

    if payment_method not in allowed_methods:
        return redirect(
            f"/bill_details/{bill_id}?" + urlencode({
                "message": "Invalid payment method."
            })
        )

    try:
        valid_payment_date = date.fromisoformat(payment_date)

        if valid_payment_date > date.today():
            raise ValueError()

    except (ValueError, TypeError):
        return redirect(
            f"/bill_details/{bill_id}?" + urlencode({
                "message": "Please enter a valid payment date."
            })
        )

    connection = get_db_connection()

    if not connection:
        return "Database Connection Failed!"

    cursor = connection.cursor()

    try:
        cursor.execute("""
            SELECT
                customer_id,
                total_amount,
                amount_paid,
                balance_amount
            FROM monthly_bills
            WHERE bill_id = %s
            FOR UPDATE
        """, (bill_id,))

        bill = cursor.fetchone()

        if not bill:
            raise ValueError("Bill not found!")

        customer_id = bill[0]
        total_amount = Decimal(str(bill[1] or 0))
        previous_paid = Decimal(str(bill[2] or 0))
        outstanding_balance = Decimal(str(bill[3] or 0))

        if outstanding_balance <= 0:
            raise ValueError("This bill is already fully paid!")

        if amount > outstanding_balance:
            raise ValueError(
                f"Payment cannot exceed outstanding balance "
                f"of Rs. {outstanding_balance:.2f}"
            )

        new_paid_amount = (
            previous_paid + amount
        ).quantize(Decimal("0.01"))

        new_balance = (
            total_amount - new_paid_amount
        ).quantize(Decimal("0.01"))

        if new_balance < 0:
            raise ValueError("Invalid payment amount!")

        cursor.execute("""
            INSERT INTO payments
            (
                bill_id,
                customer_id,
                amount_paid,
                payment_date,
                payment_method,
                notes
            )
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (
            bill_id,
            customer_id,
            amount,
            valid_payment_date,
            payment_method,
            notes or None
        ))

        cursor.execute("""
            UPDATE monthly_bills
            SET amount_paid = %s,
                balance_amount = %s
            WHERE bill_id = %s
        """, (
            new_paid_amount,
            new_balance,
            bill_id
        ))

        connection.commit()

        if new_balance == 0:
            message = "Payment recorded successfully! Bill fully paid."
        else:
            message = (
                f"Payment recorded successfully! "
                f"Remaining balance: Rs. {new_balance:.2f}"
            )

    except ValueError as e:
        connection.rollback()
        message = str(e)

    except Exception as e:
        connection.rollback()
        message = f"Error recording payment: {e}"

    finally:
        cursor.close()
        connection.close()

    return redirect(
        f"/bill_details/{bill_id}?" + urlencode({
            "message": message
        })
    )


# ==========================================
# PAYMENT HISTORY
# ==========================================

@app.route("/payments")
def payments():

    if not owner_required():
        return redirect("/")

    search = request.args.get("search", "").strip()

    connection = get_db_connection()

    if not connection:
        return "Database Connection Failed!"

    cursor = connection.cursor()

    try:
        search_value = f"%{search}%"

        cursor.execute("""
            SELECT
                p.payment_id,
                c.customer_name,
                c.mobile_number,
                mb.bill_month,
                mb.bill_year,
                p.amount_paid,
                p.payment_method,
                p.payment_date,
                p.notes
            FROM payments p
            JOIN customers c
                ON p.customer_id = c.customer_id
            JOIN monthly_bills mb
                ON p.bill_id = mb.bill_id
            WHERE c.customer_name LIKE %s
               OR c.mobile_number LIKE %s
            ORDER BY
                p.payment_date DESC,
                p.payment_id DESC
        """, (
            search_value,
            search_value
        ))

        payment_list = cursor.fetchall()

        cursor.execute("""
            SELECT COALESCE(SUM(p.amount_paid), 0)
            FROM payments p
            JOIN customers c
                ON p.customer_id = c.customer_id
            WHERE c.customer_name LIKE %s
               OR c.mobile_number LIKE %s
        """, (
            search_value,
            search_value
        ))

        total_collection = cursor.fetchone()[0] or 0

        cursor.execute("""
            SELECT COUNT(*)
            FROM payments p
            JOIN customers c
                ON p.customer_id = c.customer_id
            WHERE c.customer_name LIKE %s
               OR c.mobile_number LIKE %s
        """, (
            search_value,
            search_value
        ))

        total_payments = cursor.fetchone()[0]

    except Exception as e:
        return f"Error loading payment history: {e}"

    finally:
        cursor.close()
        connection.close()

    return render_template(
        "payments.html",
        payments=payment_list,
        search=search,
        total_collection=total_collection,
        total_payments=total_payments,
        month_names=calendar.month_name
    )


# ==========================================
# AREA-WISE WHATSAPP BILL DELIVERY
# ==========================================

@app.route("/area_bills")
def area_bills():

    if not owner_required():
        return redirect("/")

    selected_area = request.args.get("area_id", "").strip()

    connection = get_db_connection()

    if not connection:
        return "Database Connection Failed!"

    cursor = connection.cursor()

    try:
        cursor.execute("""
            SELECT area_id, area_name
            FROM areas
            ORDER BY area_name
        """)

        area_list = cursor.fetchall()

        customer_list = []

        if selected_area:

            try:
                area_id = int(selected_area)
            except ValueError:
                return "Invalid delivery area!"

            cursor.execute("""
                SELECT
                    c.customer_id,
                    c.customer_name,
                    c.mobile_number,
                    mb.bill_month,
                    mb.bill_year,
                    COALESCE(mb.total_amount, 0),
                    COALESCE(mb.amount_paid, 0),
                    COALESCE(mb.balance_amount, 0)
                FROM customers c
                LEFT JOIN monthly_bills mb
                    ON mb.bill_id = (
                        SELECT mb2.bill_id
                        FROM monthly_bills mb2
                        WHERE mb2.customer_id = c.customer_id
                        ORDER BY
                            mb2.bill_year DESC,
                            mb2.bill_month DESC,
                            mb2.bill_id DESC
                        LIMIT 1
                    )
                WHERE c.area_id = %s
                  AND c.status = 'Active'
                ORDER BY c.customer_name
            """, (area_id,))

            customers_in_area = cursor.fetchall()

            for customer in customers_in_area:

                customer_name = customer[1]
                mobile_number = str(customer[2] or "").strip()

                bill_month = customer[3]
                bill_year = customer[4]

                total_amount = Decimal(str(customer[5] or 0))
                amount_paid = Decimal(str(customer[6] or 0))
                balance_amount = Decimal(str(customer[7] or 0))

                if bill_month and bill_year:

                    month_text = (
                        f"{calendar.month_name[bill_month]} {bill_year}"
                    )

                    message = (
                        f"Hello {customer_name},\n\n"
                        f"Your newspaper bill for {month_text} is ready.\n\n"
                        f"Total Bill: Rs. {total_amount:.2f}\n"
                        f"Amount Paid: Rs. {amount_paid:.2f}\n"
                        f"Pending Amount: Rs. {balance_amount:.2f}\n\n"
                        "Thank you!"
                    )

                else:
                    message = (
                        f"Hello {customer_name},\n\n"
                        "Your newspaper bill has not been generated yet.\n\n"
                        "Thank you!"
                    )

                customer_list.append((
                    customer[0],
                    customer_name,
                    mobile_number,
                    bill_month,
                    bill_year,
                    total_amount,
                    amount_paid,
                    balance_amount,
                    message
                ))

    except Exception as e:
        return f"Error loading area-wise bills: {e}"

    finally:
        cursor.close()
        connection.close()

    return render_template(
        "area_bills.html",
        areas=area_list,
        customers=customer_list,
        selected_area=selected_area,
        month_names=calendar.month_name
    )


# ==========================================
# LOGOUT
# ==========================================

@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    return redirect("/")


# ==========================================
# RUN APPLICATION
# ==========================================

if __name__ == "__main__":
    app.run(debug=True)
