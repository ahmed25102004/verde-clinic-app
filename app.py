import os
import json
import time
import shutil
import threading
import requests
import gzip
from datetime import datetime, timedelta
from flask import Flask, render_template, request, redirect, url_for, session

from dotenv import load_dotenv
load_dotenv()

from db import get_conn, init_db, seed_packages, DB_PATH
from auth import login_required
from models import Package, WhatsAppSettings

# Import controllers and blueprints
from controllers.customer_controller import (
    customer_search, customer_detail, register_customer,
    add_booking_to_customer, delete_customer, update_customer_medical
)
from controllers.employee_controller import employee_bp
from controllers.booking_controller import booking_bp
from controllers.report_controller import report_bp
from controllers.backup_controller import backup_bp
from controllers.expense_controller import expense_bp
from controllers.whatsapp_controller import whatsapp_bp
from controllers.reservations_controller import reservations_bp

from werkzeug.middleware.proxy_fix import ProxyFix

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)
init_db()

# Secret key configuration with persistent fallback
secret_key = os.environ.get("POS_SECRET")
if not secret_key:
    secret_key = "la_verde_beauty_clinic_al_masala_secure_key_2026"
app.secret_key = secret_key

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE=os.environ.get('SESSION_COOKIE_SAMESITE', 'Lax'),
    SESSION_COOKIE_SECURE=(os.environ.get('USE_HTTPS', '0') == '1'),
    PERMANENT_SESSION_LIFETIME=timedelta(days=30)
)


@app.after_request
def optimize_response(response):
    # Enable aggressive caching for static assets
    if request.path.startswith('/static'):
        response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
        return response

    # Dynamic Gzip compression for text, html, json, javascript, svg
    accept_encoding = request.headers.get('Accept-Encoding', '')
    if 'gzip' in accept_encoding.lower() and 200 <= response.status_code < 300 and 'Content-Encoding' not in response.headers:
        content_type = response.headers.get('Content-Type', '')
        compressible_types = ('text/', 'application/json', 'application/javascript', 'image/svg+xml')
        if any(ct in content_type for ct in compressible_types):
            data = response.get_data()
            if len(data) >= 500:
                compressed_data = gzip.compress(data, compresslevel=6)
                response.set_data(compressed_data)
                response.headers['Content-Encoding'] = 'gzip'
                response.headers['Content-Length'] = len(compressed_data)
                response.headers['Vary'] = 'Accept-Encoding'

    return response

@app.template_filter('whatsapp_phone')
def whatsapp_phone_filter(phone):
    if not phone:
        return ""
    phone = str(phone).strip()
    phone = "".join(c for c in phone if c.isdigit())
    if phone.startswith('00'):
        phone = phone[2:]
    if phone.startswith('200'):
        phone = '2' + phone[2:]
    if phone.startswith('01') and len(phone) == 11:
        phone = '2' + phone
    elif phone.startswith('1') and len(phone) == 10:
        phone = '20' + phone
    return phone


def whatsapp_background_agent():
    while True:
        try:
            with app.app_context():
                settings = WhatsAppSettings.get_settings()
                if settings and settings.get('is_active') == 1:
                    instance_id = settings.get('instance_id')
                    api_token = settings.get('api_token')
                    tomorrow = (datetime.now() + timedelta(days=1)).strftime('%Y-%m-%d')

                    conn = get_conn()
                    cur = conn.cursor()
                    cur.execute('''
                        SELECT b.id, c.name, c.phone, p.name 
                        FROM bookings b
                        JOIN customers c ON b.customer_id = c.id
                        JOIN packages p ON b.package_id = p.id
                        WHERE b.next_session_date = ? AND b.reminder_sent = 0
                    ''', (tomorrow,))
                    reminders = cur.fetchall()
                    conn.close()

                    for rid, cname, cphone, pname in reminders:
                        formatted_phone = whatsapp_phone_filter(cphone)
                        msg = f"مرحباً {cname}، نذكرك بموعد جلستك القادمة ({pname}) غداً في مركزنا. ننتظرك بكل حب."

                        success = False
                        error_msg = ""
                        try:
                            if instance_id and "instance" in instance_id:
                                url = f"https://api.ultramsg.com/{instance_id}/messages/chat"
                                payload = {"token": api_token, "to": formatted_phone, "body": msg}
                                response = requests.post(url, data=payload, timeout=5)
                                if response.status_code == 200:
                                    res_json = response.json()
                                    if res_json.get('sent') == 'true' or res_json.get('id'):
                                        success = True
                                    else:
                                        error_msg = f"UltraMsg Error: {response.text}"
                                else:
                                    error_msg = f"UltraMsg HTTP Error: {response.status_code}"
                            elif instance_id:
                                status_url = f"https://api.green-api.com/waInstance{instance_id}/getStateInstance/{api_token}"
                                try:
                                    status_resp = requests.get(status_url, timeout=3)
                                    if status_resp.status_code == 200:
                                        state = status_resp.json().get('stateInstance')
                                        if state != 'authorized':
                                            error_msg = f"Green-API: الرقم غير متصل ({state})."
                                            raise Exception(error_msg)
                                except Exception as e:
                                    if "Green-API:" in str(e):
                                        raise e

                                url = f"https://api.green-api.com/waInstance{instance_id}/sendMessage/{api_token}"
                                payload = {"chatId": f"{formatted_phone}@c.us", "message": msg}
                                response = requests.post(url, json=payload, timeout=5)
                                if response.status_code == 200:
                                    res_json = response.json()
                                    if res_json.get('idMessage'):
                                        success = True
                                    else:
                                        error_msg = f"Green-API Error: {response.text}"
                                else:
                                    error_msg = f"Green-API HTTP Error: {response.status_code}"

                            upd_conn = get_conn()
                            upd_cur = upd_conn.cursor()
                            if success:
                                upd_cur.execute("UPDATE bookings SET reminder_sent = 1 WHERE id = ?", (rid,))
                                upd_cur.execute("INSERT INTO notifications (message, type) VALUES (?, ?)",
                                            (f"تم إرسال تذكير لـ {cname} ({formatted_phone})", "success"))
                            else:
                                upd_cur.execute("INSERT INTO notifications (message, type) VALUES (?, ?)",
                                            (f"فشل إرسال تذكير لـ {cname} ({formatted_phone}): {error_msg[:100]}", "danger"))
                            upd_conn.commit()
                            upd_conn.close()
                            time.sleep(1)
                        except Exception as e:
                            print(f"Error sending WhatsApp to {cphone}: {e}")
                            try:
                                upd_conn = get_conn()
                                upd_cur = upd_conn.cursor()
                                upd_cur.execute("INSERT INTO notifications (message, type) VALUES (?, ?)",
                                            (f"خطأ تقني في إرسال تذكير لـ {cname}: {str(e)[:100]}", "danger"))
                                upd_conn.commit()
                                upd_conn.close()
                            except Exception:
                                pass
        except Exception as e:
            print(f"Background Agent Error: {e}")
        time.sleep(3600)


_public_signup_cached = None
_last_public_signup_check = 0

@app.context_processor
def inject_global_vars():
    clinic_name = os.environ.get('CLINIC_NAME', 'عيادة الدكتورة بسمة رياض')
    clinic_short_name = os.environ.get('CLINIC_SHORT_NAME', 'عيادة د. بسمة رياض')
    is_demo = (os.environ.get('DEMO_MODE', '0') == '1')
    res = {
        'allow_public_signup': False,
        'unread_count': 0,
        'notifications': [],
        'clinic_name': clinic_name,
        'clinic_short_name': clinic_short_name,
        'is_demo': is_demo
    }
    if request.path.startswith('/static'):
        return res

    global _public_signup_cached, _last_public_signup_check
    now_ts = time.time()

    # For unauthenticated requests (e.g. login page), avoid hitting the DB on every single hit
    if not session.get('employee_id'):
        if _public_signup_cached is None or (now_ts - _last_public_signup_check > 60):
            conn = None
            try:
                conn = get_conn()
                cur = conn.cursor()
                cur.execute('SELECT COUNT(*) FROM employees')
                cnt = cur.fetchone()[0]
                _public_signup_cached = (cnt == 0)
                _last_public_signup_check = now_ts
            except Exception:
                _public_signup_cached = False
            finally:
                if conn:
                    try:
                        conn.close()
                    except Exception:
                        pass
        res['allow_public_signup'] = _public_signup_cached
        return res

    conn = None
    try:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute('SELECT COUNT(*) FROM notifications WHERE is_read = 0')
        res['unread_count'] = cur.fetchone()[0]
        cur.execute('SELECT id, message, type, created_at FROM notifications ORDER BY created_at DESC LIMIT 5')
        res['notifications'] = cur.fetchall()
    except Exception:
        pass
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass
    return res




# ------------------------------
# Register Blueprints
# ------------------------------
app.register_blueprint(employee_bp)
app.register_blueprint(booking_bp)
app.register_blueprint(report_bp)
app.register_blueprint(backup_bp)
app.register_blueprint(expense_bp)
app.register_blueprint(whatsapp_bp)
app.register_blueprint(reservations_bp)

# ------------------------------
# Customer Controller URL Rules
# ------------------------------
app.add_url_rule('/customer', 'customer_search', customer_search, methods=['GET'])
app.add_url_rule('/customer/<int:customer_id>', 'customer', customer_detail, methods=['GET'])
app.add_url_rule('/customer/<int:customer_id>', 'customer_detail', customer_detail, methods=['GET'])
app.add_url_rule('/register', 'register', register_customer, methods=['GET', 'POST'])
app.add_url_rule('/customer/<int:customer_id>/add_booking', 'add_booking_existing', add_booking_to_customer, methods=['POST'])
app.add_url_rule('/customers/<int:customer_id>/delete', 'delete_customer', delete_customer, methods=['POST'])
app.add_url_rule('/customer/<int:customer_id>/update_medical', 'update_customer_medical', update_customer_medical, methods=['POST'])

# Endpoint aliases for template compatibility
if 'employee.login' in app.view_functions:
    app.add_url_rule('/login', 'login', view_func=app.view_functions['employee.login'], methods=['GET', 'POST'])
if 'employee.logout' in app.view_functions:
    app.add_url_rule('/logout', 'logout', view_func=app.view_functions['employee.logout'])
if 'employee.signup' in app.view_functions:
    app.add_url_rule('/signup', 'signup', view_func=app.view_functions['employee.signup'], methods=['GET', 'POST'])
if 'employee.employees' in app.view_functions:
    app.add_url_rule('/employees', 'employees', view_func=app.view_functions['employee.employees'], methods=['GET', 'POST'])
if 'employee.employees_change_password' in app.view_functions:
    app.add_url_rule('/employees/change_password', 'employees_change_password', view_func=app.view_functions['employee.employees_change_password'], methods=['POST'])
if 'report.dashboard' in app.view_functions:
    app.add_url_rule('/dashboard', 'dashboard', view_func=app.view_functions['report.dashboard'])
if 'report.packages_admin' in app.view_functions:
    app.add_url_rule('/packages', 'packages_admin', view_func=app.view_functions['report.packages_admin'], methods=['GET', 'POST'])
if 'report.packages_edit' in app.view_functions:
    app.add_url_rule('/packages/edit', 'packages_edit', view_func=app.view_functions['report.packages_edit'], methods=['GET', 'POST'])
if 'report.packages_delete' in app.view_functions:
    app.add_url_rule('/packages/delete', 'packages_delete', view_func=app.view_functions['report.packages_delete'], methods=['GET', 'POST'])
if 'expense.expenses' in app.view_functions:
    app.add_url_rule('/expenses', 'expenses', view_func=app.view_functions['expense.expenses'])
if 'backup.backups_list' in app.view_functions:
    app.add_url_rule('/backups', 'backups_list', view_func=app.view_functions['backup.backups_list'])
if 'backup.backup_create' in app.view_functions:
    app.add_url_rule('/backups/create', 'backup_create', view_func=app.view_functions['backup.backup_create'])
if 'backup.backup_download' in app.view_functions:
    app.add_url_rule('/backups/download/<path:fname>', 'backup_download', view_func=app.view_functions['backup.backup_download'])
if 'backup.backup_delete' in app.view_functions:
    app.add_url_rule('/backups/delete/<path:fname>', 'backup_delete', view_func=app.view_functions['backup.backup_delete'])
if 'backup.backup_restore' in app.view_functions:
    app.add_url_rule('/backups/restore/<path:fname>', 'backup_restore', view_func=app.view_functions['backup.backup_restore'])
if 'backup.backup_upload' in app.view_functions:
    app.add_url_rule('/backups/upload', 'backup_upload', view_func=app.view_functions['backup.backup_upload'], methods=['POST'])
if 'whatsapp.read_all_notifications' in app.view_functions:
    app.add_url_rule('/notifications/read_all', 'read_all_notifications', view_func=app.view_functions['whatsapp.read_all_notifications'])
if 'reservations.customers_tomorrow' in app.view_functions:
    app.add_url_rule('/customers_tomorrow', 'customers_tomorrow', view_func=app.view_functions['reservations.customers_tomorrow'])
    app.add_url_rule('/customers/tomorrow', 'customers_tomorrow_alias', view_func=app.view_functions['reservations.customers_tomorrow'])
if 'reservations.booking_whatsapp' in app.view_functions:
    app.add_url_rule('/booking/whatsapp/<int:id>', 'booking_whatsapp', view_func=app.view_functions['reservations.booking_whatsapp'])
if 'reservations.booking_sms' in app.view_functions:
    app.add_url_rule('/booking/sms/<int:id>', 'booking_sms', view_func=app.view_functions['reservations.booking_sms'])


@app.route("/")
def index():
    if not session.get("employee_id"):
        return redirect(url_for("login"))

    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT id, category, name, price FROM packages WHERE (is_active = 1 OR is_active IS NULL) ORDER BY id DESC")
    all_packages = cur.fetchall()
    conn.close()

    packages_by_cat = {
        "cosmetic_sessions": [],
        "cosmetic_packages": [],
        "laser_sessions": [],
        "laser_packages": [],
        "pulse_packages": []
    }
    for p in all_packages:
        cat = p["category"]
        if cat in packages_by_cat:
            packages_by_cat[cat].append((p["id"], p["name"], p["price"]))

    return render_template("index.html", 
                         cosmetic_sessions=packages_by_cat["cosmetic_sessions"],
                         cosmetic_packages=packages_by_cat["cosmetic_packages"],
                         laser_sessions=packages_by_cat["laser_sessions"],
                         laser_packages=packages_by_cat["laser_packages"],
                         pulse_packages=packages_by_cat["pulse_packages"])


if __name__ == "__main__":
    init_db()
    seed_packages()

    if os.environ.get('WERKZEUG_RUN_MAIN') == 'true':
        agent_thread = threading.Thread(target=whatsapp_background_agent, daemon=True)
        agent_thread.start()

    port = int(os.environ.get("PORT", 5007))
    debug = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(host="0.0.0.0", port=port, debug=debug)
