"""
Demo Data Seeder for Clinic Management System
Populates realistic, 100% fictional data for demonstrations, screen recordings, and client previews.
Usage:
    python seed_demo.py           # Seed only if database has no customers yet
    python seed_demo.py --reset   # Wipe demo data and regenerate fresh dates (today/tomorrow)
"""

import os
import sys
from datetime import datetime, date, timedelta
from werkzeug.security import generate_password_hash
from db import get_conn, init_db, seed_packages, seed_reservation_defaults


def seed_demo_data(reset=False):
    init_db(force=True)
    seed_packages()
    seed_reservation_defaults()

    conn = get_conn()
    conn.isolation_level = None  # Manage transaction explicitly for multi-worker safety
    cur = conn.cursor()

    try:
        cur.execute("BEGIN IMMEDIATE")
    except Exception:
        conn.close()
        return False

    if not reset:
        cur.execute("SELECT COUNT(*) FROM customers")
        if cur.fetchone()[0] > 0:
            cur.execute("ROLLBACK")
            conn.close()
            print("[DEMO SEED] Demo data already exists. Skipping (use --reset to regenerate).")
            return False

    if reset:
        # Clean transactional tables while keeping schema intact
        for tbl in [
            "payments", "sessions", "bookings", "customers",
            "expenses", "calendar_bookings", "waitlist", "downtimes",
            "doctor_rooms", "doctors", "notifications", "auth_failures"
        ]:
            try:
                cur.execute(f"DELETE FROM {tbl}")
            except Exception:
                pass

    today = date.today()
    today_str = today.strftime("%Y-%m-%d")
    tomorrow_str = (today + timedelta(days=1)).strftime("%Y-%m-%d")
    yesterday_str = (today - timedelta(days=1)).strftime("%Y-%m-%d")

    def days_ago(n):
        return (today - timedelta(days=n)).strftime("%Y-%m-%d")

    def days_ahead(n):
        return (today + timedelta(days=n)).strftime("%Y-%m-%d")

    # 1. Demo Employees (Manager + Reception + Specialist)
    employees_data = [
        (1, "المدير العام", generate_password_hash("1234567"), "manager"),
        (2, "أ. ندى حسن (استقبال)", generate_password_hash("123456"), "employee"),
        (3, "أ. ياسمين طارق (أخصائية ليزر)", generate_password_hash("123456"), "employee"),
    ]
    for eid, name, ph, role in employees_data:
        cur.execute(
            "INSERT OR REPLACE INTO employees(id, name, password_hash, role) VALUES(?, ?, ?, ?)",
            (eid, name, ph, role)
        )

    # 2. Update Center & Rooms with polished demo names
    demo_center_name = os.environ.get("CLINIC_NAME", "عيادة لوميير للتجميل والليزر")
    cur.execute("SELECT id FROM centers ORDER BY id LIMIT 1")
    c_row = cur.fetchone()
    center_id = c_row[0] if c_row else 1
    cur.execute("UPDATE centers SET name = ? WHERE id = ?", (demo_center_name, center_id))

    cur.execute("SELECT id FROM rooms WHERE center_id = ? ORDER BY id", (center_id,))
    room_rows = cur.fetchall()
    room_ids = [r[0] for r in room_rows]
    room_names = [
        "غرفة 1 - ليزر كانديلا برو",
        "غرفة 2 - العناية بالبشرة والهيدرافيشال",
        "غرفة 3 - الاستشارات والحقن التجميلي",
    ]
    for idx, rname in enumerate(room_names):
        if idx < len(room_ids):
            cur.execute("UPDATE rooms SET name = ? WHERE id = ?", (rname, room_ids[idx]))
        else:
            cur.execute("INSERT INTO rooms(center_id, name) VALUES(?, ?)", (center_id, rname))
            room_ids.append(cur.lastrowid)

    # Session types
    cur.execute("SELECT id, duration_minutes FROM session_types ORDER BY duration_minutes")
    st_rows = cur.fetchall()
    st_30 = st_rows[0][0] if len(st_rows) > 0 else 1
    st_60 = st_rows[1][0] if len(st_rows) > 1 else st_30
    st_90 = st_rows[2][0] if len(st_rows) > 2 else st_60

    # 3. Demo Doctors & Room Assignments
    doctors_data = [
        ("د. سارة المنصور", 1, "السبت,الأحد,الإثنين,الثلاثاء,الأربعاء,الخميس", "10:00", "21:00", "01000001111", "#6366f1"),
        ("د. مريم الشريف", 1, "السبت,الأحد,الإثنين,الثلاثاء,الأربعاء,الجمعة", "11:00", "22:00", "01000002222", "#10b981"),
        ("أ. نورهان عادل", 1, "", "10:00", "21:00", "01000003333", "#f59e0b"),
    ]
    doctor_ids = []
    for d in doctors_data:
        cur.execute(
            """INSERT INTO doctors(name, active, available_days, start_time, end_time, phone, color)
               VALUES(?, ?, ?, ?, ?, ?, ?)""",
            d
        )
        doctor_ids.append(cur.lastrowid)

    # Assign each doctor to relevant rooms
    dr_assignments = [
        (doctor_ids[0], room_ids[2], "10:00", "21:00", ""),
        (doctor_ids[0], room_ids[1], "10:00", "21:00", ""),
        (doctor_ids[1], room_ids[1], "11:00", "22:00", ""),
        (doctor_ids[1], room_ids[0], "11:00", "22:00", ""),
        (doctor_ids[2], room_ids[0], "10:00", "21:00", ""),
    ]
    for doc_id, rm_id, st, en, days in dr_assignments:
        cur.execute(
            "INSERT OR REPLACE INTO doctor_rooms(doctor_id, room_id, start_time, end_time, days) VALUES(?, ?, ?, ?, ?)",
            (doc_id, rm_id, st, en, days)
        )

    # 4. Lookup available packages dynamically
    cur.execute("SELECT id, category, name, sessions_count, price FROM packages WHERE (is_active = 1 OR is_active IS NULL)")
    pkgs = [dict(r) for r in cur.fetchall()]
    by_cat = {}
    for p in pkgs:
        by_cat.setdefault(p["category"], []).append(p)

    def pick_pkg(category, idx=0):
        lst = by_cat.get(category) or pkgs
        return lst[idx % len(lst)]

    # 5. Demo Customers (20 realistic fictional names)
    customers_spec = [
        ("منة الله طارق", "01012345601", "عميلة VIP - تفضل المواعيد المسائية", "بشرة حساسة، يُفضل استخدام جل تبريد إضافي", "لا يوجد", "تفضل أ. نورهان", "لا توجد أمراض مزمنة"),
        ("يارا حسام الدين", "01012345602", "متابعة باكدج ليزر جسم كامل", "استجابة ممتازة من الجلسة الثانية", "لا يوجد", "مواعيد الظهر", "لا يوجد"),
        ("سلمى محمود سامي", "01112345603", "عروسة - فرحها الشهر القادم", "تحتاج جلسات نضارة قبل الفرح بأسبوعين", "حساسية بسيطة من العطور القوية", "غرفة 2", "لا يوجد"),
        ("دينا علاء محمد", "01212345604", "ترشيح من صديقة", "بشرة مختلطة تميل للدهنية", "لا يوجد", "تفضل د. سارة", "لا يوجد"),
        ("هبة إبراهيم حسن", "01012345605", "باكدج تقشير بارد", "تلتزم بالكريم المرطب والواقي الشمسي", "لا يوجد", "صباحاً", "لا يوجد"),
        ("ندى وليد الشاذلي", "01512345606", "باكدج نبضات ليزر", "جلسات منتظمة كل 4 أسابيع", "لا يوجد", "مساءً", "لا يوجد"),
        ("ريهام أحمد فتحي", "01012345607", "عميلة دائمة منذ 6 أشهر", "نتائج ممتازة مع الديرما بن", "لا يوجد", "تفضل د. مريم", "لا يوجد"),
        ("نور أشرف كمال", "01112345608", "جلسات ليزر نصف جسم", "درجة حرارة الجهاز متوسطة", "لا يوجد", "أي موعد مناسب", "لا يوجد"),
        ("آية مصطفى السيد", "01212345609", "جلسة توريد شفايف", "لا توجد ملاحظات خاصة", "حساسية خفيفة من الليدوكايين الموضعي", "د. سارة", "لا يوجد"),
        ("مريم خالد نبيل", "01012345610", "باكدج فراكشنال ليزر", "متابعة آثار حبوب سابقة", "لا يوجد", "عطلة نهاية الأسبوع", "لا يوجد"),
        ("فرح تامر عبد الله", "01112345611", "عناية بالبشرة VIP", "بشرة جافة تحتاج ترطيب عميق", "لا يوجد", "مساءً", "لا يوجد"),
        ("إسراء شريف عادل", "01012345612", "جلسات ليزر بيكيني وأندر أرم", "استجابة سريعة للنبضات", "لا يوجد", "أ. نورهان", "لا يوجد"),
        ("رنا محمد عبد العزيز", "01512345613", "حقنة اسكين بوستر", "مراجعة بعد 14 يوم", "لا يوجد", "د. سارة", "لا يوجد"),
        ("شروق ياسر فؤاد", "01012345614", "باكدج 5100 نبضة", "مواعيد ثابتة يوم السبت", "لا يوجد", "ظهراً", "لا يوجد"),
        ("ملك عمرو هاني", "01212345615", "جلسة تنظيف بشرة عميق", "أول زيارة للمركز", "لا يوجد", "د. مريم", "لا يوجد"),
        ("تسنيم أيمن زكي", "01012345616", "باكدج جسم كامل بدون بطن وظهر", "دفع على قسطين", "لا يوجد", "مساءً", "لا يوجد"),
        ("بسنت هاني صلاح", "01112345617", "جلسة بلازما للوجه", "تحتاج متابعة بعد 3 أسابيع", "لا يوجد", "د. سارة", "لا يوجد"),
        ("روان حاتم مجدي", "01012345618", "باكدج ديرما بن 3 جلسات", "التحسن واضح بعد الجلسة الأولى", "لا يوجد", "د. مريم", "لا يوجد"),
        ("حبيبة كريم سمير", "01512345619", "جلسة ليزر وجه ورقبة", "بشرة فاتحة", "لا يوجد", "صباحاً", "لا يوجد"),
        ("ليلى عادل منصور", "01012345620", "باكدج تقشير بارد 3 جلسات", "عميلة مميزة", "لا يوجد", "د. سارة", "لا يوجد"),
    ]

    customer_ids = []
    for idx, c in enumerate(customers_spec):
        created = f"{days_ago(max(0, 22 - idx))} 12:30:00"
        cur.execute(
            """INSERT INTO customers(name, phone, note, created_at, medical_notes, allergies, preferences, medical_conditions)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?)""",
            (c[0], c[1], c[2], created, c[3], c[4], c[5], c[6])
        )
        customer_ids.append(cur.lastrowid)

    # 6. Bookings, Sessions, and Payments (rich data for Dashboard & Reports!)
    bookings_plan = [
        # (cust_idx, cat, pkg_idx, start_days_ago, sessions_done, pay_ratio, method, next_sess_offset_days, emp_id)
        (0, "laser_packages", 0, 18, 2, 1.0, "instapay", 1, 1),
        (1, "laser_packages", 1, 15, 2, 0.75, "cash", 1, 2),
        (2, "cosmetic_packages", 0, 12, 1, 1.0, "wallet", 1, 1),
        (3, "cosmetic_packages", 3, 10, 1, 1.0, "cash", 2, 2),
        (4, "cosmetic_packages", 1, 9, 1, 0.6, "instapay", 1, 1),
        (5, "pulse_packages", 2, 8, 1, 1.0, "wallet", 3, 3),
        (6, "cosmetic_packages", 2, 7, 1, 1.0, "cash", 4, 2),
        (7, "laser_packages", 2, 6, 1, 0.7, "instapay", 2, 3),
        (8, "cosmetic_packages", 5, 5, 1, 1.0, "cash", 5, 1),
        (9, "cosmetic_packages", 4, 4, 1, 0.5, "wallet", 3, 2),
        (10, "cosmetic_packages", 6, 3, 1, 1.0, "cash", 7, 1),
        (11, "laser_packages", 8, 2, 1, 1.0, "instapay", 1, 3),
        (12, "cosmetic_sessions", 4, 1, 1, 1.0, "instapay", None, 1),
        (13, "pulse_packages", 3, 1, 0, 0.8, "cash", 2, 2),
        # Today's new bookings & payments (so Today's Revenue & Sessions look lively!)
        (14, "cosmetic_sessions", 9, 0, 1, 1.0, "cash", None, 2),
        (15, "laser_packages", 1, 0, 1, 0.5, "instapay", 14, 1),
        (16, "cosmetic_sessions", 6, 0, 1, 1.0, "wallet", 14, 2),
        (17, "cosmetic_packages", 3, 0, 1, 1.0, "cash", 10, 1),
        (18, "laser_sessions", 9, 0, 1, 1.0, "cash", None, 3),
        (19, "cosmetic_packages", 1, 0, 0, 0.7, "instapay", 1, 1),
        # Repeat bookings for VIP customers (makes Top Customers chart shine)
        (0, "cosmetic_sessions", 3, 2, 1, 1.0, "instapay", None, 1),
        (2, "laser_packages", 8, 0, 1, 1.0, "wallet", 12, 3),
    ]

    for (c_idx, cat, p_idx, ago, s_done, pay_ratio, method, next_off, emp_id) in bookings_plan:
        cid = customer_ids[c_idx]
        pkg = pick_pkg(cat, p_idx)
        start_d = days_ago(ago)
        next_d = days_ahead(next_off) if next_off is not None else None
        pulses_total = 3000 if cat == "pulse_packages" else 0
        pulses_used = 850 if (cat == "pulse_packages" and s_done > 0) else 0

        cur.execute(
            """INSERT INTO bookings(
                   customer_id, package_id, total_sessions, sessions_done, start_date,
                   employee_id, pulses_total, pulses_used, next_session_date, reminder_sent
               ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, 0)""",
            (cid, pkg["id"], pkg["sessions_count"], s_done, start_d, emp_id, pulses_total, pulses_used, next_d)
        )
        bid = cur.lastrowid

        # Record completed sessions
        for s_num in range(1, s_done + 1):
            s_date = days_ago(max(0, ago - (s_num - 1) * 5))
            cur.execute(
                """INSERT INTO sessions(booking_id, session_number, date, employee_id, pulses_used, note)
                   VALUES(?, ?, ?, ?, ?, ?)""",
                (bid, s_num, s_date, emp_id, pulses_used if s_num == 1 else 0, "تمت الجلسة بنجاح والنتائج ممتازة")
            )

        # Record payment(s)
        total_price = int(pkg["price"])
        paid_amount = int(round(total_price * pay_ratio / 10.0) * 10)
        if paid_amount > 0:
            cur.execute(
                """INSERT INTO payments(booking_id, amount, method, date, employee_id)
                   VALUES(?, ?, ?, ?, ?)""",
                (bid, paid_amount, method, start_d, emp_id)
            )

    # 7. Demo Expenses (Monthly + Today)
    expenses_data = [
        ("شراء مستهلكات طبية وجل ليزر", 1450, "مواد تنظيف", days_ago(12), 1),
        ("صيانة دورية لجهاز الليزر وتنظيف العدسات", 2200, "صيانة", days_ago(8), 1),
        ("فاتورة الكهرباء الشهرية للمركز", 1850, "كهرباء", days_ago(5), 1),
        ("اشتراك الإنترنت والخط الأرضي", 450, "إنترنت", days_ago(3), 2),
        ("أدوات تعقيم ومناديل ومستلزمات الغرف", 620, "مواد تنظيف", days_ago(1), 2),
        ("مستلزمات ضيافة ومشروبات للعميلات", 350, "أخرى", today_str, 2),
    ]
    for desc, amt, cat, dt, emp_id in expenses_data:
        cur.execute(
            "INSERT INTO expenses(description, amount, category, date, employee_id) VALUES(?, ?, ?, ?, ?)",
            (desc, amt, cat, dt, emp_id)
        )

    # 8. Calendar Bookings (Yesterday + Today + Tomorrow + Next Days)
    calendar_plan = [
        # Yesterday
        (room_ids[0], "يارا حسام الدين", "جسم كامل ليزر", "01012345602", st_60, yesterday_str, "12:00", "13:00", "confirmed", "جلسة منتظمة", doctor_ids[2]),
        (room_ids[1], "رنا محمد عبد العزيز", "اسكين بوستر", "01512345613", st_30, yesterday_str, "15:00", "15:30", "confirmed", "متابعة", doctor_ids[0]),

        # Today (6 lively appointments across rooms)
        (room_ids[0], "تسنيم أيمن زكي", "جسم كامل بدون بطن وظهر", "01012345616", st_60, today_str, "11:00", "12:00", "confirmed", "الجلسة الأولى", doctor_ids[2]),
        (room_ids[1], "ملك عمرو هاني", "تنظيف بشرة عميق VIP", "01212345615", st_60, today_str, "12:00", "13:00", "confirmed", "أول زيارة", doctor_ids[1]),
        (room_ids[2], "بسنت هاني صلاح", "جلسة بلازما للوجه", "01112345617", st_30, today_str, "13:30", "14:00", "confirmed", "عميلة مؤكدة", doctor_ids[0]),
        (room_ids[0], "حبيبة كريم سمير", "ليزر وجه ورقبة", "01512345619", st_30, today_str, "15:00", "15:30", "confirmed", "", doctor_ids[2]),
        (room_ids[1], "روان حاتم مجدي", "ديرما بن بالميزوثيرابي", "01012345618", st_60, today_str, "16:30", "17:30", "pending", "بانتظار التأكيد الهاتفي", doctor_ids[1]),
        (room_ids[0], "سلمى محمود سامي", "بيكيني + لاين + اندر ارم", "01112345603", st_30, today_str, "18:00", "18:30", "confirmed", "عروسة VIP", doctor_ids[2]),

        # Tomorrow (7 appointments -> makes "عملاء بكرة" page look amazing!)
        (room_ids[0], "منة الله طارق", "ليزر جسم كامل (الجلسة 3)", "01012345601", st_90, tomorrow_str, "11:00", "12:30", "confirmed", "تذكير قبل الموعد بساعتين", doctor_ids[2]),
        (room_ids[1], "سلمى محمود سامي", "تقشير بارد للنضارة", "01112345603", st_60, tomorrow_str, "12:00", "13:00", "confirmed", "باكدج العروسة", doctor_ids[0]),
        (room_ids[2], "هبة إبراهيم حسن", "متابعة تقشير بارد", "01012345605", st_30, tomorrow_str, "13:30", "14:00", "confirmed", "", doctor_ids[0]),
        (room_ids[0], "يارا حسام الدين", "ليزر جسم كامل بدون بطن", "01012345602", st_60, tomorrow_str, "14:00", "15:00", "pending", "يرجى إرسال رسالة واتساب للتأكيد", doctor_ids[2]),
        (room_ids[1], "ليلى عادل منصور", "جلسة تقشير بارد أولى", "01012345620", st_60, tomorrow_str, "15:30", "16:30", "confirmed", "دفع 70% مقدم", doctor_ids[1]),
        (room_ids[0], "إسراء شريف عادل", "ليزر بيكيني واندر ارم", "01012345612", st_30, tomorrow_str, "17:00", "17:30", "confirmed", "", doctor_ids[2]),
        (room_ids[2], "دينا علاء محمد", "استشارة بشرة وديرما بن", "01212345604", st_30, tomorrow_str, "18:30", "19:00", "pending", "حجز جديد", doctor_ids[0]),

        # Day after tomorrow
        (room_ids[0], "نور أشرف كمال", "ليزر نصف الجسم", "01112345608", st_60, days_ahead(2), "12:00", "13:00", "confirmed", "", doctor_ids[2]),
        (room_ids[1], "شروق ياسر فؤاد", "باكدج نبضات ليزر", "01012345614", st_60, days_ahead(2), "15:00", "16:00", "confirmed", "", doctor_ids[1]),
        (room_ids[2], "مريم خالد نبيل", "فراكشنال ليزر (الجلسة 2)", "01012345610", st_60, days_ahead(3), "14:00", "15:00", "pending", "", doctor_ids[0]),
    ]

    for (rm_id, cname, area, phone, st_id, day_s, st_t, en_t, status, notes, doc_id) in calendar_plan:
        cur.execute(
            """INSERT INTO calendar_bookings(
                   center_id, room_id, customer_name, area, phone, session_type_id,
                   day, start_time, end_time, status, notes, created_by, doctor_id
               ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)""",
            (center_id, rm_id, cname, area, phone, st_id, day_s, st_t, en_t, status, notes, doc_id)
        )

    # 9. Waitlist entries
    waitlist_data = [
        (center_id, "جنى محمد رشاد", "01099887761", st_60, tomorrow_str, "تفضل موعد بعد الساعة 5 مساءً لو متاح إلغاء", datetime.now().isoformat()),
        (center_id, "كارما حسام علي", "01199887762", st_30, tomorrow_str, "جلسة تنظيف بشرة سريعة", datetime.now().isoformat()),
        (center_id, "أمنية خالد فوزي", "01299887763", st_90, days_ahead(2), "ليزر جسم كامل مع أ. نورهان", datetime.now().isoformat()),
    ]
    for w in waitlist_data:
        cur.execute(
            """INSERT INTO waitlist(center_id, customer_name, phone, session_type_id, day, notes, created_at)
               VALUES(?, ?, ?, ?, ?, ?, ?)""",
            w
        )

    # 10. Downtime entry (e.g., laser calibration block)
    cur.execute(
        """INSERT INTO downtimes(resource_type, resource_id, day, start_time, end_time)
           VALUES('room', ?, ?, '10:00', '10:45')""",
        (room_ids[0], tomorrow_str)
    )

    # 11. Notifications
    notifs = [
        ("تم تأكيد 5 مواعيد لعملاء الغد بنجاح عبر واتساب", "success", 0),
        ("تنبيه: يوجد 3 عميلات في قائمة الانتظار ليوم الغد", "info", 0),
        ("تم تسجيل دفعة انستا باي بمبلغ 2400 ج.م للعميلة تسنيم أيمن", "success", 0),
        ("موعد صيانة ومعايرة غرفة الليزر غداً من 10:00 إلى 10:45 ص", "warning", 1),
    ]
    for msg, ntype, is_read in notifs:
        cur.execute(
            "INSERT INTO notifications(message, type, is_read) VALUES(?, ?, ?)",
            (msg, ntype, is_read)
        )

    cur.execute("COMMIT")
    conn.close()
    print(f"[DEMO SEED] Successfully seeded realistic demo data for '{demo_center_name}' (today={today_str}, tomorrow={tomorrow_str}).", flush=True)
    return True


if __name__ == "__main__":
    do_reset = "--reset" in sys.argv
    seed_demo_data(reset=do_reset)
