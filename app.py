import os
from flask import Flask, render_template, request, redirect, url_for, send_file, session
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
import secrets
import psycopg2
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from io import BytesIO
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.enums import TA_CENTER
app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

# Защита всех страниц приложения
@app.before_request
def require_login():
    allowed_pages = ["login", "create_admin", "static"]

    if request.endpoint in allowed_pages:
        return None

    if "user_id" not in session:
        return redirect(url_for("login"))

pdfmetrics.registerFont(TTFont("Arial", r"C:\Windows\Fonts\arial.ttf"))
pdfmetrics.registerFont(TTFont("Arial-Bold", r"C:\Windows\Fonts\arialbd.ttf"))

# Подключение к базе данных
def get_db_connection():
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        dbname=os.getenv("DB_NAME", "clinic_db"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.environ["DB_PASSWORD"],
        port=os.getenv("DB_PORT", "5433")
)
# Проверка авторизации
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated_function


# Создание первого администратора
@app.route("/create-admin", methods=["GET", "POST"])
def create_admin():
    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("SELECT COUNT(*) FROM users")
    users_count = cur.fetchone()[0]

    if users_count > 0:
        cur.close()
        conn.close()
        return redirect(url_for("login"))

    if request.method == "POST":
        username = request.form["username"].strip()
        password = request.form["password"]

        if not username or len(password) < 8:
            cur.close()
            conn.close()
            return "Введите логин и пароль не короче 8 символов."

        password_hash = generate_password_hash(password)

        cur.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (%s, %s, %s)",
            (username, password_hash, "admin")
        )
        conn.commit()

        cur.execute("SELECT id FROM users WHERE username = %s", (username,))
        user_id = cur.fetchone()[0]

        cur.close()
        conn.close()

        session["user_id"] = user_id
        session["username"] = username
        session["role"] = "admin"

        return redirect(url_for("home"))

    cur.close()
    conn.close()
    return render_template("create_admin.html")


# Вход в систему

@app.route("/login", methods=["GET", "POST"])
def login():
    error = None

    if request.method == "POST":
        username = request.form["username"].strip()
        password = request.form["password"]

        conn = get_db_connection()
        cur = conn.cursor()

        cur.execute(
            "SELECT id, password_hash, role FROM users WHERE username = %s",
            (username,)
        )
        user = cur.fetchone()

        cur.close()
        conn.close()

        if user and check_password_hash(user[1], password):
            session.clear()
            session["user_id"] = user[0]
            session["username"] = username
            session["role"] = user[2]
            return redirect(url_for("home"))

        error = "Неверный логин или пароль"

    return render_template("login.html", error=error)



# Выход из системы
@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

# Управление сотрудниками
@app.route("/employees")
def employees():
    if session.get("role") != "admin":
        return "Доступ запрещён", 403

    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("""
        SELECT id, username, role, created_at
        FROM users
        ORDER BY id
    """)

    employees = cur.fetchall()

    cur.close()
    conn.close()

    return render_template("employees.html", employees=employees)


# Редактирование сотрудника
@app.route("/employees/edit/<int:employee_id>", methods=["GET", "POST"])
def edit_employee(employee_id):
    if session.get("role") != "admin":
        return "Доступ запрещён", 403

    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("""
        SELECT id, username, role
        FROM users
        WHERE id = %s
    """, (employee_id,))

    employee = cur.fetchone()

    if employee is None:
        cur.close()
        conn.close()
        return "Сотрудник не найден", 404

    error = None

    if request.method == "POST":
        username = request.form["username"].strip()
        role = request.form["role"]
        password = request.form.get("password", "")

        if not username:
            error = "Введите логин."
        elif role not in ["employee", "admin"]:
            error = "Неправильная роль."
        elif password and len(password) < 8:
            error = "Пароль должен содержать минимум 8 символов."
        elif employee_id == session.get("user_id") and role != "admin":
            error = "Нельзя изменить собственную роль администратора."
        else:
            try:
                if password:
                    password_hash = generate_password_hash(password)
                    cur.execute("""
                        UPDATE users
                        SET username = %s, role = %s, password_hash = %s
                        WHERE id = %s
                    """, (username, role, password_hash, employee_id))
                else:
                    cur.execute("""
                        UPDATE users
                        SET username = %s, role = %s
                        WHERE id = %s
                    """, (username, role, employee_id))

                conn.commit()
                cur.close()
                conn.close()

                return redirect(url_for("employees"))

            except psycopg2.IntegrityError:
                conn.rollback()
                error = "Такой логин уже существует."

    cur.close()
    conn.close()

    return render_template(
        "employee_edit.html",
        employee=employee,
        error=error
    )

# Удаление сотрудника
# Удаление сотрудника
@app.route("/employees/delete/<int:employee_id>", methods=["POST"])
def delete_employee(employee_id):
    if session.get("role") != "admin":
        return "Доступ запрещён", 403

    if employee_id == session.get("user_id"):
        return "Нельзя удалить собственную учётную запись", 400

    conn = get_db_connection()
    cur = conn.cursor()

    # Проверяем, существует ли сотрудник и является ли он администратором
    cur.execute(
        "SELECT role FROM users WHERE id = %s",
        (employee_id,)
    )
    employee = cur.fetchone()

    if employee is None:
        cur.close()
        conn.close()
        return "Сотрудник не найден", 404

    # Если удаляемый пользователь — администратор,
    # проверяем, сколько администраторов осталось
    if employee[0] == "admin":
        cur.execute(
            "SELECT COUNT(*) FROM users WHERE role = 'admin'"
        )
        admin_count = cur.fetchone()[0]

        if admin_count <= 1:
            cur.close()
            conn.close()
            return "Нельзя удалить последнего администратора", 400

    cur.execute(
        "DELETE FROM users WHERE id = %s",
        (employee_id,)
    )

    conn.commit()
    cur.close()
    conn.close()

    return redirect(url_for("employees"))
# Главная страница
@app.route("/")
def home():
    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("SELECT COUNT(*) FROM patients")
    patients_count = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM doctors")
    doctors_count = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM services")
    services_count = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM appointments")
    appointments_count = cur.fetchone()[0]

    cur.execute("""
        SELECT
            p.last_name || ' ' || p.first_name,
            d.last_name || ' ' || d.first_name,
            s.name,
            a.appointment_datetime,
            a.status
        FROM appointments a
        JOIN patients p ON a.patient_id = p.id
        JOIN doctors d ON a.doctor_id = d.id
        JOIN services s ON a.service_id = s.id
        ORDER BY a.appointment_datetime DESC
        LIMIT 5
    """)

    recent_appointments = cur.fetchall()

    cur.close()
    conn.close()

    return render_template(
        "index.html",
        patients_count=patients_count,
        doctors_count=doctors_count,
        services_count=services_count,
        appointments_count=appointments_count,
        recent_appointments=recent_appointments
    )




# Открытие страницы редактирования пациента
@app.route("/patients/edit/<int:patient_id>")
def edit_patient_page(patient_id):
    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("""
        SELECT id, last_name, first_name, middle_name,
               birth_date, gender, phone, email, address, category
        FROM patients
        WHERE id = %s
    """, (patient_id,))

    patient = cur.fetchone()

    cur.close()
    conn.close()

    if patient is None:
        return "Пациент не найден.", 404

    return render_template("patient_edit.html", patient=patient)


# Сохранение изменений пациента
@app.route("/patients/edit/<int:patient_id>", methods=["POST"])
def update_patient(patient_id):
    last_name = request.form["last_name"]
    first_name = request.form["first_name"]
    middle_name = request.form.get("middle_name") or None
    birth_date = request.form["birth_date"]
    gender = request.form.get("gender") or None
    phone = request.form["phone"]
    email = request.form.get("email") or None
    address = request.form.get("address") or None
    category = request.form.get("category", "Обычный")

    allowed_categories = [
        "Обычный", "Студент", "Ребёнок",
        "Пенсионер", "Инвалидность"
    ]

    if category not in allowed_categories:
        return "Выбрана неправильная категория пациента.", 400

    conn = get_db_connection()
    cur = conn.cursor()

    try:
        cur.execute("""
            UPDATE patients
            SET last_name = %s,
                first_name = %s,
                middle_name = %s,
                birth_date = %s,
                gender = %s,
                phone = %s,
                email = %s,
                address = %s,
                category = %s
            WHERE id = %s
        """, (
            last_name, first_name, middle_name,
            birth_date, gender, phone, email, address,
            category, patient_id
        ))

        conn.commit()

    except psycopg2.IntegrityError:
        conn.rollback()
        return "Такой телефон или email уже существует.", 400

    finally:
        cur.close()
        conn.close()

    return redirect(url_for("patients_page"))


# Добавление пациента

# Добавление пациента
@app.route("/patients/add", methods=["POST"])
def add_patient():
    last_name = request.form["last_name"]
    first_name = request.form["first_name"]
    middle_name = request.form.get("middle_name") or None
    birth_date = request.form["birth_date"]
    gender = request.form.get("gender") or None
    phone = request.form["phone"]
    email = request.form.get("email") or None
    address = request.form.get("address") or None

    category = request.form.get("category", "Обычный")

    allowed_categories = [
        "Обычный",
        "Студент",
        "Ребёнок",
        "Пенсионер",
        "Инвалидность"
    ]

    if category not in allowed_categories:
        return "Выбрана неправильная категория пациента.", 400

    conn = get_db_connection()
    cur = conn.cursor()

    try:
        cur.execute("""
            INSERT INTO patients
            (last_name, first_name, middle_name, birth_date,
             gender, phone, email, address, category)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """, (
            last_name, first_name, middle_name, birth_date,
            gender, phone, email, address, category
        ))

        conn.commit()

    except psycopg2.IntegrityError:
        conn.rollback()
        return "Не удалось добавить пациента: проверьте данные (возможно, такой телефон или email уже есть).", 400

    finally:
        cur.close()
        conn.close()

    return redirect(url_for("patients_page"))



# Удаление пациента
@app.route("/patients/delete/<int:patient_id>", methods=["POST"])
def delete_patient(patient_id):
    conn = get_db_connection()
    cur = conn.cursor()

    try:
        cur.execute(
            "DELETE FROM patients WHERE id = %s",
            (patient_id,)
        )
        conn.commit()

    except psycopg2.IntegrityError:
        conn.rollback()
        cur.close()
        conn.close()
        return "Нельзя удалить пациента: у него есть записи на приём. Сначала удалите или измените связанные записи."

    cur.close()
    conn.close()

    return redirect(url_for("patients_page"))


# Список врачей
@app.route("/doctors")
def doctors_page():
    search = request.args.get("search", "")

    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("""
        SELECT id, last_name, first_name, middle_name,
               phone, email, hire_date, is_active
        FROM doctors
        WHERE last_name ILIKE %s
           OR first_name ILIKE %s
        ORDER BY id
    """, (f"%{search}%", f"%{search}%"))

    doctors = cur.fetchall()

    cur.close()
    conn.close()

    return render_template(
        "doctors.html",
        doctors=doctors,
        search=search
    )
# Список пациентов
@app.route("/patients")
def patients_page():
    search = request.args.get("search", "")

    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("""
        SELECT id, last_name, first_name, middle_name,
               birth_date, phone, email, category
        FROM patients
        WHERE last_name ILIKE %s OR first_name ILIKE %s
        ORDER BY id
    """, (f"%{search}%", f"%{search}%"))

    patients = cur.fetchall()

    cur.close()
    conn.close()

    return render_template(
        "patients.html",
        patients=patients,
        search=search,
        error=None
    )



# Добавление врача
@app.route("/doctors/add", methods=["POST"])
def add_doctor():
    last_name = request.form["last_name"]
    first_name = request.form["first_name"]
    middle_name = request.form.get("middle_name") or None
    phone = request.form["phone"]
    email = request.form.get("email") or None
    hire_date = request.form["hire_date"]

    conn = get_db_connection()
    cur = conn.cursor()

    try:
        cur.execute("""
            INSERT INTO doctors
            (last_name, first_name, middle_name, phone,
             email, hire_date, is_active)
            VALUES (%s, %s, %s, %s, %s, %s, TRUE)
        """, (
            last_name, first_name, middle_name,
            phone, email, hire_date
        ))

        conn.commit()

    except psycopg2.IntegrityError:
        conn.rollback()
        cur.close()
        conn.close()
        return "Такой телефон или email уже существует."

    cur.close()
    conn.close()

    return redirect(url_for("doctors_page"))


# Список услуг
@app.route("/services")
def services_page():
    search = request.args.get("search", "")

    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("""
    SELECT id, name, description, is_active, price
    FROM services
    WHERE name ILIKE %s
    ORDER BY id
""", (f"%{search}%",))

    services = cur.fetchall()

    cur.close()
    conn.close()

    return render_template(
        "services.html",
        services=services,
        search=search
    )

# Страница редактирования врача
@app.route("/doctors/edit/<int:doctor_id>")
def edit_doctor_page(doctor_id):
    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("""
        SELECT id, last_name, first_name, middle_name,
               phone, email, hire_date, is_active
        FROM doctors
        WHERE id = %s
    """, (doctor_id,))

    doctor = cur.fetchone()

    cur.close()
    conn.close()

    if doctor is None:
        return "Врач не найден.", 404

    return render_template("doctor_edit.html", doctor=doctor)


# Сохранение изменений врача
@app.route("/doctors/edit/<int:doctor_id>", methods=["POST"])
def update_doctor(doctor_id):
    last_name = request.form["last_name"]
    first_name = request.form["first_name"]
    middle_name = request.form.get("middle_name") or None
    phone = request.form["phone"]
    email = request.form.get("email") or None
    hire_date = request.form["hire_date"]
    is_active = request.form["is_active"] == "true"

    conn = get_db_connection()
    cur = conn.cursor()

    try:
        cur.execute("""
            UPDATE doctors
            SET last_name = %s,
                first_name = %s,
                middle_name = %s,
                phone = %s,
                email = %s,
                hire_date = %s,
                is_active = %s
            WHERE id = %s
        """, (
            last_name, first_name, middle_name,
            phone, email, hire_date, is_active, doctor_id
        ))

        conn.commit()

    except psycopg2.IntegrityError:
        conn.rollback()
        cur.close()
        conn.close()
        return "Такой телефон или email уже существует."

    cur.close()
    conn.close()

    return redirect(url_for("doctors_page"))


# Удаление врача
@app.route("/doctors/delete/<int:doctor_id>", methods=["POST"])
def delete_doctor(doctor_id):
    conn = get_db_connection()
    cur = conn.cursor()

    try:
        cur.execute(
            "DELETE FROM doctors WHERE id = %s",
            (doctor_id,)
        )
        conn.commit()

    except psycopg2.IntegrityError:
        conn.rollback()
        cur.close()
        conn.close()
        return "Нельзя удалить врача, так как с ним связаны записи на приём."

    cur.close()
    conn.close()

    return redirect(url_for("doctors_page"))


# Добавление услуги
@app.route("/services/add", methods=["POST"])
def add_service():
    name = request.form["name"]
    description = request.form.get("description") or None
    price = request.form.get("price", "0").replace(",", ".")

    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("""
        INSERT INTO services (name, description, is_active, price)
        VALUES (%s, %s, TRUE, %s)
    """, (name, description, price))

    conn.commit()
    cur.close()
    conn.close()

    return redirect(url_for("services_page"))


# Получение данных для страницы записей
def get_appointment_form_data(cur):
    cur.execute("""
        SELECT
            p.id,
            p.last_name,
            p.first_name,
            p.middle_name,
            p.category,
            COALESCE(pd.discount_percent, 0)
        FROM patients p
        LEFT JOIN patient_discounts pd
            ON pd.category = p.category
        ORDER BY p.last_name
    """)
    patients = cur.fetchall()

    cur.execute("""
        SELECT id, last_name, first_name, middle_name
        FROM doctors
        WHERE is_active = TRUE
        ORDER BY last_name
    """)
    doctors = cur.fetchall()

    cur.execute("""
        SELECT id, name, price
        FROM services
        WHERE is_active = TRUE
        ORDER BY name
    """)
    services = cur.fetchall()

    return patients, doctors, services

# Страница редактирования услуги
@app.route("/services/edit/<int:service_id>")
def edit_service_page(service_id):
    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("""
    SELECT id, name, description, is_active, price
    FROM services
    WHERE id = %s
""", (service_id,))

    service = cur.fetchone()

    cur.close()
    conn.close()

    if service is None:
        return "Услуга не найдена.", 404

    return render_template("service_edit.html", service=service)


# Сохранение изменений услуги
@app.route("/services/edit/<int:service_id>", methods=["POST"])
def update_service(service_id):
    name = request.form["name"]
    description = request.form.get("description") or None
    is_active = request.form["is_active"] == "true"
    price = request.form.get("price", "0").replace(",", ".")

    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("""
        UPDATE services
        SET name = %s,
            description = %s,
            is_active = %s,
            price = %s
        WHERE id = %s
    """, (name, description, is_active, price, service_id))

    conn.commit()
    cur.close()
    conn.close()

    return redirect(url_for("services_page"))


# Удаление услуги
@app.route("/services/delete/<int:service_id>", methods=["POST"])
def delete_service(service_id):
    conn = get_db_connection()
    cur = conn.cursor()

    try:
        cur.execute(
            "DELETE FROM services WHERE id = %s",
            (service_id,)
        )
        conn.commit()

    except psycopg2.IntegrityError:
        conn.rollback()
        cur.close()
        conn.close()
        return "Нельзя удалить услугу, так как она используется в записях на приём."

    cur.close()
    conn.close()

    return redirect(url_for("services_page"))


# Страница записей

# Страница записей с фильтрами
@app.route("/appointments")
def appointments_page():
    patient_search = request.args.get("patient", "").strip()
    doctor_filter = request.args.get("doctor", "").strip()
    status_filter = request.args.get("status", "").strip()
    date_filter = request.args.get("date", "").strip()

    conn = get_db_connection()
    cur = conn.cursor()

    patients, doctors, services = get_appointment_form_data(cur)

    # Список всех врачей для фильтра
    cur.execute("""
        SELECT id, last_name, first_name
        FROM doctors
        ORDER BY last_name
    """)
    filter_doctors = cur.fetchall()

    # Основной запрос
    query = """
    SELECT
        a.id,
        p.last_name || ' ' || p.first_name,
        d.last_name || ' ' || d.first_name,
        s.name,
        a.appointment_datetime,
        a.status,
        a.notes,
        p.category,
        a.base_price,
        a.discount_percent,
        a.final_price
    FROM appointments a
    JOIN patients p ON a.patient_id = p.id
    JOIN doctors d ON a.doctor_id = d.id
    JOIN services s ON a.service_id = s.id
    WHERE 1=1
"""

    params = []

    # Поиск пациента
    if patient_search:
        query += """
            AND (
                p.last_name ILIKE %s
                OR p.first_name ILIKE %s
            )
        """
        params.extend([
            f"%{patient_search}%",
            f"%{patient_search}%"
        ])

    # Фильтр по врачу
    if doctor_filter.isdigit():
        query += " AND a.doctor_id = %s"
        params.append(int(doctor_filter))

    # Фильтр по статусу
    allowed_statuses = [
        "Запланирован", "Завершен", "Отменен", "Не явился"
    ]

    if status_filter in allowed_statuses:
        query += " AND a.status = %s"
        params.append(status_filter)

    # Фильтр по дате
    if date_filter:
        query += " AND a.appointment_datetime::date = %s"
        params.append(date_filter)

    query += " ORDER BY a.appointment_datetime DESC"

    cur.execute(query, tuple(params))
    appointments = cur.fetchall()

    cur.close()
    conn.close()

    return render_template(
        "appointments.html",
        patients=patients,
        doctors=doctors,
        services=services,
        appointments=appointments,
        filter_doctors=filter_doctors,
        filters={
            "patient": patient_search,
            "doctor": doctor_filter,
            "status": status_filter,
            "date": date_filter
        }
    )


#
# Добавление записи с автоматическим расчётом скидки
@app.route("/appointments/add", methods=["POST"])
def add_appointment():
    patient_id = request.form["patient_id"]
    doctor_id = request.form["doctor_id"]
    service_id = request.form["service_id"]
    appointment_datetime = request.form["appointment_datetime"]
    status = request.form["status"]
    notes = request.form.get("notes") or None

    conn = get_db_connection()
    cur = conn.cursor()

    try:
        cur.execute("""
            INSERT INTO appointments
            (
                patient_id,
                doctor_id,
                service_id,
                appointment_datetime,
                status,
                notes,
                base_price,
                discount_percent,
                final_price
            )
            SELECT
                p.id,
                %s,
                s.id,
                %s,
                %s,
                %s,
                s.price,
                COALESCE(pd.discount_percent, 0),
                ROUND(
                    s.price * (
                        1 - COALESCE(pd.discount_percent, 0) / 100
                    ),
                    2
                )
            FROM patients p
            CROSS JOIN services s
            LEFT JOIN patient_discounts pd
                ON pd.category = p.category
            WHERE p.id = %s
              AND s.id = %s
        """, (
            doctor_id,
            appointment_datetime,
            status,
            notes,
            patient_id,
            service_id
        ))

        if cur.rowcount == 0:
            conn.rollback()
            return "Пациент или услуга не найдены.", 400

        conn.commit()

    except Exception:
        conn.rollback()
        raise

    finally:
        cur.close()
        conn.close()

    return redirect(url_for("appointments_page"))



# Открытие формы редактирования
@app.route("/appointments/edit/<int:appointment_id>")
def edit_appointment_page(appointment_id):
    conn = get_db_connection()
    cur = conn.cursor()

    patients, doctors, services = get_appointment_form_data(cur)

    cur.execute("""
        SELECT id, patient_id, doctor_id, service_id,
               appointment_datetime, status, notes
        FROM appointments
        WHERE id = %s
    """, (appointment_id,))

    appointment = cur.fetchone()

    cur.close()
    conn.close()

    if appointment is None:
        return "Запись не найдена.", 404

    return render_template(
        "appointment_edit.html",
        appointment=appointment,
        patients=patients,
        doctors=doctors,
        services=services
    )


# Сохранение изменений записи
# Сохранение изменений записи с пересчётом скидки
@app.route("/appointments/edit/<int:appointment_id>", methods=["POST"])
def update_appointment(appointment_id):
    patient_id = request.form["patient_id"]
    doctor_id = request.form["doctor_id"]
    service_id = request.form["service_id"]
    appointment_datetime = request.form["appointment_datetime"]
    status = request.form["status"]
    notes = request.form.get("notes") or None

    conn = get_db_connection()
    cur = conn.cursor()

    try:
        cur.execute("""
            UPDATE appointments AS a
            SET
                patient_id = p.id,
                doctor_id = %s,
                service_id = s.id,
                appointment_datetime = %s,
                status = %s,
                notes = %s,
                base_price = s.price,
                discount_percent = COALESCE(pd.discount_percent, 0),
                final_price = ROUND(
                    s.price * (
                        1 - COALESCE(pd.discount_percent, 0) / 100
                    ),
                    2
                )
            FROM patients p
            CROSS JOIN services s
            LEFT JOIN patient_discounts pd
                ON pd.category = p.category
            WHERE a.id = %s
              AND p.id = %s
              AND s.id = %s
        """, (
            doctor_id,
            appointment_datetime,
            status,
            notes,
            appointment_id,
            patient_id,
            service_id
        ))

        if cur.rowcount == 0:
            conn.rollback()
            return "Запись, пациент или услуга не найдены.", 400

        conn.commit()

    except Exception:
        conn.rollback()
        raise

    finally:
        cur.close()
        conn.close()

    return redirect(url_for("appointments_page"))


# Удаление записи
@app.route("/appointments/delete/<int:appointment_id>", methods=["POST"])
def delete_appointment(appointment_id):
    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("""
        DELETE FROM appointments
        WHERE id = %s
    """, (appointment_id,))

    conn.commit()
    cur.close()
    conn.close()

    return redirect(url_for("appointments_page"))

# Страница отчётов

@app.route("/reports")
def reports_page():
    start_date = request.args.get("start_date", "")
    end_date = request.args.get("end_date", "")

    conn = get_db_connection()
    cur = conn.cursor()

    where = " WHERE 1=1"
    params = []

    if start_date:
        where += " AND appointment_datetime::date >= %s"
        params.append(start_date)

    if end_date:
        where += " AND appointment_datetime::date <= %s"
        params.append(end_date)

    # Основная статистика
    cur.execute("""
        SELECT
            COUNT(*),
            COUNT(*) FILTER (WHERE status = 'Завершен'),
            COUNT(*) FILTER (WHERE status = 'Отменен'),
            COUNT(*) FILTER (WHERE status = 'Не явился'),
            COUNT(DISTINCT patient_id)
        FROM appointments
    """ + where, tuple(params))

    statistics = cur.fetchone()

    total, completed, cancelled, missed, patients_count = statistics

    # Популярные услуги
    cur.execute("""
        SELECT s.name, COUNT(a.id)
        FROM appointments a
        JOIN services s ON a.service_id = s.id
    """ + where.replace("appointment_datetime", "a.appointment_datetime") + """
        GROUP BY s.id, s.name
        ORDER BY COUNT(a.id) DESC
    """, tuple(params))

    popular_services = cur.fetchall()

    # Статистика по врачам
    cur.execute("""
        SELECT
            d.last_name || ' ' || d.first_name,
            COUNT(a.id)
        FROM appointments a
        JOIN doctors d ON a.doctor_id = d.id
    """ + where.replace("appointment_datetime", "a.appointment_datetime") + """
        GROUP BY d.id, d.last_name, d.first_name
        ORDER BY COUNT(a.id) DESC
    """, tuple(params))

    doctor_stats = cur.fetchall()

    cur.close()
    conn.close()

    return render_template(
        "reports.html",
        total=total,
        completed=completed,
        cancelled=cancelled,
        missed=missed,
        patients_count=patients_count,
        popular_services=popular_services,
        doctor_stats=doctor_stats,
        start_date=start_date,
        end_date=end_date
    )


@app.route("/reports/export")
def export_reports():
    start_date = request.args.get("start_date", "")
    end_date = request.args.get("end_date", "")

    conn = get_db_connection()
    cur = conn.cursor()

    where = " WHERE 1=1"
    params = []

    if start_date:
        where += " AND appointment_datetime::date >= %s"
        params.append(start_date)

    if end_date:
        where += " AND appointment_datetime::date <= %s"
        params.append(end_date)

    # Общая статистика
    cur.execute("""
        SELECT
            COUNT(*),
            COUNT(*) FILTER (WHERE status = 'Завершен'),
            COUNT(*) FILTER (WHERE status = 'Отменен'),
            COUNT(*) FILTER (WHERE status = 'Не явился'),
            COUNT(DISTINCT patient_id)
        FROM appointments
    """ + where, tuple(params))

    statistics = cur.fetchone()

    # Услуги
    cur.execute("""
        SELECT s.name, COUNT(a.id)
        FROM appointments a
        JOIN services s ON a.service_id = s.id
    """ + where.replace("appointment_datetime", "a.appointment_datetime") + """
        GROUP BY s.id, s.name
        ORDER BY COUNT(a.id) DESC
    """, tuple(params))

    services = cur.fetchall()

    # Врачи
    cur.execute("""
        SELECT d.last_name || ' ' || d.first_name, COUNT(a.id)
        FROM appointments a
        JOIN doctors d ON a.doctor_id = d.id
    """ + where.replace("appointment_datetime", "a.appointment_datetime") + """
        GROUP BY d.id, d.last_name, d.first_name
        ORDER BY COUNT(a.id) DESC
    """, tuple(params))

    doctors = cur.fetchall()

    cur.close()
    conn.close()

    # Создание Excel
    wb = Workbook()
    ws = wb.active
    ws.title = "Отчёт клиники"

    ws["A1"] = "ОТЧЁТ МЕДИЦИНСКОЙ КЛИНИКИ"
    ws["A1"].font = Font(size=16, bold=True)

    ws["A3"] = "Показатель"
    ws["B3"] = "Количество"

    stats_names = [
        "Всего приёмов",
        "Завершено",
        "Отменено",
        "Не явились",
        "Уникальные пациенты"
    ]

    for i, name in enumerate(stats_names, start=4):
        ws.cell(i, 1, name)
        ws.cell(i, 2, statistics[i - 4])

    row = 11
    ws.cell(row, 1, "ВОСТРЕБОВАННЫЕ УСЛУГИ")
    ws.cell(row + 1, 1, "Услуга")
    ws.cell(row + 1, 2, "Количество записей")

    for i, item in enumerate(services, start=row + 2):
        ws.cell(i, 1, item[0])
        ws.cell(i, 2, item[1])

    row = row + len(services) + 4
    ws.cell(row, 1, "ПРИЁМЫ ПО ВРАЧАМ")
    ws.cell(row + 1, 1, "Врач")
    ws.cell(row + 1, 2, "Количество приёмов")

    for i, item in enumerate(doctors, start=row + 2):
        ws.cell(i, 1, item[0])
        ws.cell(i, 2, item[1])

    # Оформление заголовков
    for cell in ["A3", "B3"]:
        ws[cell].font = Font(bold=True, color="FFFFFF")
        ws[cell].fill = PatternFill(
            start_color="176B87",
            end_color="176B87",
            fill_type="solid"
        )

    ws.column_dimensions["A"].width = 32
    ws.column_dimensions["B"].width = 24

    # Сохранение в память
    output = BytesIO()
    wb.save(output)
    output.seek(0)

    return send_file(
        output,
        as_attachment=True,
        download_name="otchet_kliniki.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )


@app.route("/reports/export/pdf")
def export_reports_pdf():
    start_date = request.args.get("start_date", "")
    end_date = request.args.get("end_date", "")

    conn = get_db_connection()
    cur = conn.cursor()

    where = " WHERE 1=1"
    params = []

    if start_date:
        where += " AND appointment_datetime::date >= %s"
        params.append(start_date)

    if end_date:
        where += " AND appointment_datetime::date <= %s"
        params.append(end_date)

    # Общая статистика
    cur.execute("""
        SELECT
            COUNT(*),
            COUNT(*) FILTER (WHERE status = 'Завершен'),
            COUNT(*) FILTER (WHERE status = 'Отменен'),
            COUNT(*) FILTER (WHERE status = 'Не явился'),
            COUNT(DISTINCT patient_id)
        FROM appointments
    """ + where, tuple(params))

    statistics = cur.fetchone()

    # Популярные услуги
    cur.execute("""
        SELECT s.name, COUNT(a.id)
        FROM appointments a
        JOIN services s ON a.service_id = s.id
    """ + where.replace("appointment_datetime", "a.appointment_datetime") + """
        GROUP BY s.id, s.name
        ORDER BY COUNT(a.id) DESC
    """, tuple(params))

    services = cur.fetchall()

    # Приёмы по врачам
    cur.execute("""
        SELECT d.last_name || ' ' || d.first_name, COUNT(a.id)
        FROM appointments a
        JOIN doctors d ON a.doctor_id = d.id
    """ + where.replace("appointment_datetime", "a.appointment_datetime") + """
        GROUP BY d.id, d.last_name, d.first_name
        ORDER BY COUNT(a.id) DESC
    """, tuple(params))

    doctors = cur.fetchall()

    cur.close()
    conn.close()

    # Создание PDF
    output = BytesIO()

    doc = SimpleDocTemplate(
        output,
        pagesize=A4,
        rightMargin=40,
        leftMargin=40,
        topMargin=40,
        bottomMargin=40
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "MyTitle",
        parent=styles["Title"],
        fontName="Arial-Bold",
        fontSize=16,
        alignment=TA_CENTER,
        spaceAfter=20
    )

    normal_style = ParagraphStyle(
        "MyNormal",
        parent=styles["Normal"],
        fontName="Arial",
        fontSize=10,
        leading=14
    )

    heading_style = ParagraphStyle(
        "MyHeading",
        parent=styles["Heading2"],
        fontName="Arial-Bold",
        fontSize=12,
        spaceBefore=15,
        spaceAfter=8
    )

    elements = []

    elements.append(Paragraph(
        "ОТЧЁТ МЕДИЦИНСКОЙ КЛИНИКИ",
        title_style
    ))

    period = "За весь период"

    if start_date or end_date:
        period = f"Период: {start_date or 'начало'} — {end_date or 'настоящее время'}"

    elements.append(Paragraph(period, normal_style))
    elements.append(Spacer(1, 15))

    # Статистика
    elements.append(Paragraph("Общая статистика", heading_style))

    stats_data = [
        ["Показатель", "Количество"],
        ["Всего приёмов", str(statistics[0])],
        ["Завершено", str(statistics[1])],
        ["Отменено", str(statistics[2])],
        ["Не явились", str(statistics[3])],
        ["Уникальные пациенты", str(statistics[4])]
    ]

    stats_table = Table(stats_data, colWidths=[300, 150])

    stats_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#176B87")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, -1), "Arial"),
        ("FONTNAME", (0, 0), (-1, 0), "Arial-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("PADDING", (0, 0), (-1, -1), 8)
    ]))

    elements.append(stats_table)

    # Популярные услуги
    elements.append(Paragraph("Востребованные услуги", heading_style))

    services_data = [["Услуга", "Количество записей"]]

    for service in services:
        services_data.append([
            Paragraph(str(service[0]), normal_style),
            str(service[1])
        ])

    services_table = Table(services_data, colWidths=[300, 150])

    services_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#176B87")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, -1), "Arial"),
        ("FONTNAME", (0, 0), (-1, 0), "Arial-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("PADDING", (0, 0), (-1, -1), 8)
    ]))

    elements.append(services_table)

    # Врачи
    elements.append(Paragraph("Приёмы по врачам", heading_style))

    doctors_data = [["Врач", "Количество приёмов"]]

    for doctor in doctors:
        doctors_data.append([
            Paragraph(str(doctor[0]), normal_style),
            str(doctor[1])
        ])

    doctors_table = Table(doctors_data, colWidths=[300, 150])

    doctors_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#176B87")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, -1), "Arial"),
        ("FONTNAME", (0, 0), (-1, 0), "Arial-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("PADDING", (0, 0), (-1, -1), 8)
    ]))

    elements.append(doctors_table)

    doc.build(elements)

    output.seek(0)

    return send_file(
        output,
        as_attachment=True,
        download_name="otchet_kliniki.pdf",
        mimetype="application/pdf"
    )


# Добавление сотрудника
@app.route("/employees/add", methods=["GET", "POST"])
def add_employee():
    if session.get("role") != "admin":
        return "Доступ запрещён", 403

    error = None

    if request.method == "POST":
        username = request.form["username"].strip()
        password = request.form["password"]
        role = request.form["role"]

        if not username or len(password) < 8:
            error = "Введите логин и пароль не короче 8 символов."
        elif role not in ["employee", "admin"]:
            error = "Выбрана неправильная роль."
        else:
            conn = get_db_connection()
            cur = conn.cursor()

            try:
                password_hash = generate_password_hash(password)

                cur.execute("""
                    INSERT INTO users (username, password_hash, role)
                    VALUES (%s, %s, %s)
                """, (username, password_hash, role))

                conn.commit()
                cur.close()
                conn.close()

                return redirect(url_for("employees"))

            except psycopg2.IntegrityError:
                conn.rollback()
                cur.close()
                conn.close()
                error = "Такой логин уже существует."

    return render_template("employee_add.html", error=error)

# Запуск приложения
if __name__ == "__main__":
    app.run(debug=True)
