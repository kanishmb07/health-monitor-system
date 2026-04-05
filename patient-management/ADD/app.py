from flask import Flask, render_template, request, redirect, url_for, session, make_response, flash
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
from functools import wraps
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from io import BytesIO

app = Flask(__name__)
app.secret_key = "your_secret_key_here"  # Change this in production
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///patients.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

# Security constants (for initial admin, but now using DB)
USERNAME = "admin"
PASSWORD = "password"

# ---------------- MODELS ----------------
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(150), unique=True, nullable=False)
    password_hash = db.Column(db.String(150), nullable=False)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Patient(db.Model):
    id = db.Column(db.String(8), primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    age = db.Column(db.Integer, nullable=False)
    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    deleted_at = db.Column(db.DateTime, nullable=True)
    records = db.relationship('Record', backref='patient', lazy=True, cascade='all, delete-orphan')
    details = db.relationship('PatientDetails', backref='patient', lazy=True, uselist=False, cascade='all, delete-orphan')

class Record(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.String(8), db.ForeignKey('patient.id'), nullable=False)
    hr = db.Column(db.Integer, nullable=False)
    bp = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(50), nullable=False)
    time = db.Column(db.String(50), nullable=False)
    notes = db.Column(db.Text)

class PatientDetails(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.String(8), db.ForeignKey('patient.id'), nullable=False)
    admitted_date = db.Column(db.String(50), nullable=False)
    gender = db.Column(db.String(10))
    phone = db.Column(db.String(15))
    address = db.Column(db.Text)
    blood_group = db.Column(db.String(5))
    handling_doctor = db.Column(db.String(150))
    disease_name = db.Column(db.String(150))
    treatments = db.Column(db.Text)
    medicines = db.Column(db.Text)
    fees_paid = db.Column(db.String(5))

# ---------------- HELPERS ----------------
def get_patient(patient_id):
    """Helper to get patient by ID, returns None if not found."""
    return Patient.query.get(patient_id)

def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return wrapper

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']

        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            session['user_id'] = user.id
            return redirect(url_for('dashboard'))
        flash("Invalid credentials")
    return render_template("login.html")

@app.route('/logout')
def logout():
    session.pop('user_id', None)
    return redirect(url_for('landing'))

# ---------------- LOGIC ----------------
def calculate_status(bp):
    if bp > 140:
        return "Critical"
    elif bp >= 120:
        return "Warning"
    return "Normal"

def trend(records):
    if len(records) < 3:
        return "Stable"
    last = [r.bp for r in records[-3:]]
    if last[0] < last[1] < last[2]:
        return "High Risk: Increasing BP"
    return "Stable"

# ✅ NEW: REAL DASHBOARD STATS
def get_stats():
    patients = Patient.query.filter_by(is_deleted=False).all()
    total = len(patients)
    critical = 0
    bp_values = []

    for p in patients:
        # Get the latest record
        latest_record = Record.query.filter_by(patient_id=p.id).order_by(Record.time.desc()).first()
        if latest_record:
            bp_values.append(latest_record.bp)
            if latest_record.status == "Critical":
                critical += 1

    avg_bp = round(sum(bp_values) / len(bp_values), 1) if bp_values else 0

    return total, critical, avg_bp

# ---------------- ROUTES ----------------
@app.route('/')
def landing():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    return render_template('landing.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']

        if User.query.filter_by(username=username).first():
            flash("Username already exists.")
            return redirect(request.url)

        user = User(username=username)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()

        flash("Registration successful! Please login.")
        return redirect(url_for('login'))

    return render_template('register.html')

@app.route('/dashboard')
@login_required
def dashboard():
    # Get query parameters
    search = request.args.get('search', '').strip().lower()
    filter_type = request.args.get('filter', 'all')
    page = request.args.get('page', 1, type=int)
    per_page = 5

    # Get all active patients (not deleted)
    patients = Patient.query.filter_by(is_deleted=False).all()

    # Apply search filter
    if search:
        filtered_patients = []
        for p in patients:
            if search in p.name.lower():
                filtered_patients.append(p)
            elif p.details:
                if (p.details.disease_name and search in p.details.disease_name.lower()) or \
                   (p.details.handling_doctor and search in p.details.handling_doctor.lower()):
                    filtered_patients.append(p)
        patients = filtered_patients

    # Get latest record for each patient and apply status filter logic
    patient_data = []
    for p in patients:
        latest_record = Record.query.filter_by(patient_id=p.id).order_by(Record.time.desc()).first()
        patient_data.append({
            'patient': p,
            'latest_record': latest_record
        })

    if filter_type == 'critical':
        patient_data = [pd for pd in patient_data if pd['latest_record'] and pd['latest_record'].status == 'Critical']

    # Pagination
    total = len(patient_data)
    total_pages = (total + per_page - 1) // per_page if total > 0 else 1
    if page < 1:
        page = 1
    if page > total_pages:
        page = total_pages

    start = (page - 1) * per_page
    end = start + per_page
    page_data = patient_data[start:end]

    # Stats (based on entire filtered set)
    critical_count = sum(1 for pd in patient_data if pd['latest_record'] and pd['latest_record'].status == 'Critical')
    bp_values = [pd['latest_record'].bp for pd in patient_data if pd['latest_record']]
    avg_bp = round(sum(bp_values) / len(bp_values), 1) if bp_values else 0

    return render_template(
        "index.html",
        patients=[pd['patient'] for pd in page_data],
        patient_data=page_data,
        total=total,
        critical=critical_count,
        avg_bp=avg_bp,
        search=search,
        filter_type=filter_type,
        current_page=page,
        total_pages=total_pages
    )

@app.route('/add', methods=['GET', 'POST'])
@login_required
def add_patient():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        if not name:
            flash("Name cannot be empty")
            return redirect(request.url)

        try:
            age = int(request.form['age'])
            if age <= 0 or age > 150:
                raise ValueError("Invalid age range")
        except ValueError:
            flash("Age must be a valid integer between 1 and 150.")
            return redirect(request.url)

        import uuid
        patient = Patient(
            id=str(uuid.uuid4())[:8],
            name=name,
            age=age
        )
        db.session.add(patient)
        db.session.commit()
        flash("Patient added successfully.")
        return redirect(url_for('dashboard'))

    return render_template("add_patient.html", edit=False)

@app.route('/edit_patient/<id>', methods=['GET', 'POST'])
@login_required
def edit_patient(id):
    patient = get_patient(id)
    if not patient:
        flash("Patient not found.")
        return redirect(url_for('dashboard'))

    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        if not name:
            flash("Name cannot be empty")
            return redirect(request.url)

        try:
            age = int(request.form['age'])
            if age <= 0 or age > 150:
                raise ValueError("Invalid age range")
        except ValueError:
            flash("Age must be a valid integer between 1 and 150.")
            return redirect(request.url)

        patient.name = name
        patient.age = age
        db.session.commit()

        flash("Patient updated successfully.")
        return redirect(url_for('dashboard'))

    return render_template("add_patient.html", patient=patient, edit=True)

# ✅ DELETE PATIENT (Soft Delete)
@app.route('/delete/<id>')
@login_required
def delete_patient(id):
    try:
        p = get_patient(id)
        if not p:
            flash("Patient not found.")
            return redirect(url_for('dashboard'))

        p.is_deleted = True
        p.deleted_at = datetime.now()
        db.session.commit()
        flash("✅ Patient deleted successfully.")
        return redirect(url_for('dashboard'))
    except Exception as e:
        db.session.rollback()
        flash("❌ Error deleting patient. Please try again.")
        return redirect(url_for('dashboard'))

# ✅ VIEW DELETED PATIENTS
@app.route('/deleted_patients')
@login_required
def deleted_patients():
    page = request.args.get('page', 1, type=int)
    per_page = 5
    
    # Get all deleted patients
    deleted = Patient.query.filter_by(is_deleted=True).all()
    
    # Pagination
    total = len(deleted)
    total_pages = (total + per_page - 1) // per_page if total > 0 else 1
    if page < 1:
        page = 1
    if page > total_pages:
        page = total_pages
    
    start = (page - 1) * per_page
    end = start + per_page
    page_data = deleted[start:end]
    
    return render_template(
        "deleted_patients.html",
        patients=page_data,
        total=total,
        current_page=page,
        total_pages=total_pages
    )

# ✅ RESTORE PATIENT
@app.route('/restore/<id>')
@login_required
def restore_patient(id):
    try:
        p = get_patient(id)
        if not p:
            flash("Patient not found.")
            return redirect(url_for('deleted_patients'))
        
        if not p.is_deleted:
            flash("This patient is not deleted.")
            return redirect(url_for('deleted_patients'))
        
        p.is_deleted = False
        p.deleted_at = None
        db.session.commit()
        flash("✅ Patient restored successfully.")
        return redirect(url_for('deleted_patients'))
    except Exception as e:
        db.session.rollback()
        flash("❌ Error restoring patient. Please try again.")
        return redirect(url_for('deleted_patients'))

# ✅ PERMANENT DELETE PATIENT
@app.route('/permanent_delete/<id>')
@login_required
def permanent_delete_patient(id):
    try:
        p = get_patient(id)
        if not p:
            flash("Patient not found.")
            return redirect(url_for('deleted_patients'))
        
        db.session.delete(p)
        db.session.commit()
        flash("✅ Patient permanently deleted.")
        return redirect(url_for('deleted_patients'))
    except Exception as e:
        db.session.rollback()
        flash("❌ Error permanently deleting patient. Please try again.")
        return redirect(url_for('deleted_patients'))

@app.route('/patient/<id>')
@login_required
def patient_detail(id):
    p = get_patient(id)
    if not p:
        flash("Patient not found.")
        return redirect(url_for('dashboard'))

    # Order records by time
    records = Record.query.filter_by(patient_id=id).order_by(Record.time).all()
    labels = [r.time for r in records] if records else []
    hr = [r.hr for r in records] if records else []
    bp = [r.bp for r in records] if records else []

    return render_template(
        "patient.html",
        patient=p,
        records=records,
        labels=labels,
        hr_data=hr,
        bp_data=bp,
        trend=trend(records) if records else "No data"
    )

@app.route('/add_record/<id>', methods=['GET', 'POST'])
@login_required
def add_record(id):
    p = get_patient(id)
    if not p:
        flash("Patient not found.")
        return redirect(url_for('dashboard'))

    if request.method == 'POST':
        try:
            hr = int(request.form['hr'])
            bp = int(request.form['bp'])
            if hr <= 0 or hr > 300 or bp <= 0 or bp > 300:
                raise ValueError("Invalid range")
        except ValueError:
            flash("Heart rate and blood pressure must be valid integers between 1 and 300.")
            return redirect(request.url)

        record = Record(
            patient_id=id,
            hr=hr,
            bp=bp,
            status=calculate_status(bp),
            time=datetime.now().strftime("%Y-%m-%d %H:%M"),
            notes=request.form['notes']
        )
        db.session.add(record)
        db.session.commit()

        flash("Record added successfully.")
        return redirect(url_for('patient_detail', id=id))

    return render_template("add_record.html", patient=p, edit=False)

@app.route('/edit_record/<int:record_id>', methods=['GET', 'POST'])
@login_required
def edit_record(record_id):
    record = Record.query.get(record_id)
    if not record:
        flash("Record not found.")
        return redirect(url_for('dashboard'))

    p = record.patient
    if not p:
        flash("Patient record not found.")
        return redirect(url_for('dashboard'))

    if request.method == 'POST':
        try:
            hr = int(request.form['hr'])
            bp = int(request.form['bp'])
            if hr <= 0 or hr > 300 or bp <= 0 or bp > 300:
                raise ValueError("Invalid range")
        except ValueError:
            flash("Heart rate and blood pressure must be valid integers between 1 and 300.")
            return redirect(request.url)

        record.hr = hr
        record.bp = bp
        record.status = calculate_status(bp)
        record.notes = request.form['notes']
        db.session.commit()

        flash("Record updated successfully.")
        return redirect(url_for('patient_detail', id=p.id))

    return render_template("add_record.html", patient=p, record=record, edit=True)

# -------- DETAILS --------
@app.route('/add_details/<id>', methods=['GET', 'POST'])
@login_required
def add_details(id):
    p = get_patient(id)
    if not p:
        flash("Patient not found.")
        return redirect(url_for('dashboard'))

    if request.method == 'POST':
        phone = request.form.get('phone', '').strip()
        if not phone.isdigit() or len(phone) != 10:
            flash("Phone number must be exactly 10 digits.")
            return redirect(request.url)

        try:
            if p.details:
                details = p.details
                details.admitted_date = request.form['admitted_date']
                details.gender = request.form.get('gender', '')
                details.phone = phone
                details.address = request.form.get('address', '')
                details.blood_group = request.form.get('blood_group', '')
                details.handling_doctor = request.form.get('handling_doctor', '')
                details.disease_name = request.form.get('disease_name', '')
                details.treatments = request.form['treatments']
                details.medicines = request.form['medicines']
                details.fees_paid = request.form.get('fees_paid', 'No')
            else:
                details = PatientDetails(
                    patient_id=id,
                    admitted_date=request.form['admitted_date'],
                    gender=request.form.get('gender', ''),
                    phone=phone,
                    address=request.form.get('address', ''),
                    blood_group=request.form.get('blood_group', ''),
                    handling_doctor=request.form.get('handling_doctor', ''),
                    disease_name=request.form.get('disease_name', ''),
                    treatments=request.form['treatments'],
                    medicines=request.form['medicines'],
                    fees_paid=request.form.get('fees_paid', 'No')
                )
                db.session.add(details)
            db.session.commit()
            flash("Details saved successfully.")
        except Exception as e:
            flash("An error occurred while saving details. Please try again.")
            return redirect(request.url)

        return redirect(url_for('patient_detail', id=id))

    return render_template("add_details.html", patient=p, edit=False)

@app.route('/edit_details/<id>', methods=['GET', 'POST'])
@login_required
def edit_details(id):
    p = get_patient(id)
    if not p:
        flash("Patient not found.")
        return redirect(url_for('dashboard'))

    details = p.details
    if not details:
        flash("No details to edit for this patient.")
        return redirect(url_for('add_details', id=id))

    if request.method == 'POST':
        phone = request.form.get('phone', '').strip()
        if not phone.isdigit() or len(phone) != 10:
            flash("Phone number must be exactly 10 digits.")
            return redirect(request.url)

        try:
            details.admitted_date = request.form['admitted_date']
            details.gender = request.form.get('gender', '')
            details.phone = phone
            details.address = request.form.get('address', '')
            details.blood_group = request.form.get('blood_group', '')
            details.handling_doctor = request.form.get('handling_doctor', '')
            details.disease_name = request.form.get('disease_name', '')
            details.treatments = request.form['treatments']
            details.medicines = request.form['medicines']
            details.fees_paid = request.form.get('fees_paid', 'No')
            db.session.commit()
            flash("Details updated successfully.")
            return redirect(url_for('view_details', id=id))
        except Exception:
            flash("An error occurred while updating details. Please try again.")
            return redirect(request.url)

    return render_template("add_details.html", patient=p, details=details, edit=True)

@app.route('/details/<id>')
@login_required
def view_details(id):
    p = get_patient(id)
    if not p:
        flash("Patient not found.")
        return redirect(url_for('dashboard'))
    if not p.details:
        flash("No details available for this patient.")
        return redirect(url_for('patient_detail', id=id))

    return render_template("details.html", patient=p)

# -------- EXPORT --------
@app.route('/export/<id>')
@login_required
def export(id):
    p = get_patient(id)
    if not p:
        flash("Patient not found.")
        return redirect(url_for('dashboard'))

    records = Record.query.filter_by(patient_id=id).order_by(Record.time).all()
    if not records:
        flash("No records to export.")
        return redirect(url_for('patient_detail', id=id))

    # Create PDF buffer
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=letter)
    styles = getSampleStyleSheet()

    # Custom styles
    title_style = ParagraphStyle(
        'CustomTitle',
        parent=styles['Heading1'],
        fontSize=24,
        spaceAfter=30,
        alignment=1,  # Center alignment
        textColor=colors.HexColor('#6366f1')
    )

    header_style = ParagraphStyle(
        'Header',
        parent=styles['Normal'],
        fontSize=12,
        textColor=colors.gray
    )

    section_style = ParagraphStyle(
        'Section',
        parent=styles['Heading2'],
        fontSize=16,
        spaceAfter=15,
        textColor=colors.HexColor('#6366f1')
    )

    # Build PDF content
    content = []

    # Header
    content.append(Paragraph("HealthSys", title_style))
    content.append(Paragraph("Patient Health Report", styles['Heading2']))
    content.append(Spacer(1, 12))

    # Patient Info
    patient_info = f"""
    <b>Patient Name:</b> {p.name}<br/>
    <b>Age:</b> {p.age} years<br/>
    <b>Report Generated:</b> {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
    """
    content.append(Paragraph(patient_info, header_style))
    content.append(Spacer(1, 20))

    # Summary Section
    content.append(Paragraph("Summary", section_style))

    total_records = len(records)
    latest_record = records[-1] if records else None
    patient_trend = trend(records)

    summary_data = f"""
    <b>Total Records:</b> {total_records}<br/>
    <b>Latest BP Status:</b> {latest_record.status if latest_record else 'N/A'}<br/>
    <b>Health Trend:</b> {patient_trend}
    """
    content.append(Paragraph(summary_data, styles['Normal']))
    content.append(Spacer(1, 20))

    # Records Table
    content.append(Paragraph("Health Records", section_style))

    # Table data with improved headers
    table_data = [['Date & Time', 'Heart Rate\n(bpm)', 'Blood Pressure\n(mmHg)', 'Status', 'Notes']]

    for r in records:
        # Format notes - handle long text and empty notes
        notes = r.notes.strip() if r.notes and r.notes.strip() else 'No notes'
        if len(notes) > 50:  # Truncate very long notes for PDF readability
            notes = notes[:47] + '...'

        table_data.append([
            r.time,           # Date & Time
            f"{r.hr}",        # Heart Rate with units
            f"{r.bp}",        # Blood Pressure with units
            r.status,         # Status
            notes             # Notes (formatted)
        ])

    # Create table with better column widths
    table = Table(table_data, colWidths=[1.8*inch, 1.1*inch, 1.3*inch, 1.1*inch, 2.2*inch])

    # Table style with improved alignment
    table_style = TableStyle([
        # Header row
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#6366f1')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 11),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 10),
        ('TOPPADDING', (0, 0), (-1, 0), 8),

        # Data rows
        ('BACKGROUND', (0, 1), (-1, -1), colors.white),
        ('TEXTCOLOR', (0, 1), (-1, -1), colors.black),
        ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
        ('FONTSIZE', (0, 1), (-1, -1), 9),
        ('TOPPADDING', (0, 1), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 1), (-1, -1), 8),
        ('LEFTPADDING', (0, 1), (-1, -1), 6),
        ('RIGHTPADDING', (0, 1), (-1, -1), 6),

        # Column-specific alignments
        ('ALIGN', (0, 1), (0, -1), 'LEFT'),    # Date & Time - Left align
        ('ALIGN', (1, 1), (1, -1), 'CENTER'),  # Heart Rate - Center align
        ('ALIGN', (2, 1), (2, -1), 'CENTER'),  # Blood Pressure - Center align
        ('ALIGN', (3, 1), (3, -1), 'CENTER'),  # Status - Center align
        ('ALIGN', (4, 1), (4, -1), 'LEFT'),    # Notes - Left align

        # Grid lines
        ('GRID', (0, 0), (-1, -1), 0.5, colors.gray),
        ('BOX', (0, 0), (-1, -1), 1.5, colors.black),

        # Header bottom border
        ('LINEBELOW', (0, 0), (-1, 0), 1.5, colors.black),
    ])

    # Apply conditional coloring for status
    for i, row in enumerate(table_data[1:], 1):  # Skip header
        status = row[3]
        if status == 'Critical':
            table_style.add('BACKGROUND', (3, i), (3, i), colors.HexColor('#fee2e2'))
            table_style.add('TEXTCOLOR', (3, i), (3, i), colors.HexColor('#dc2626'))
            table_style.add('FONTNAME', (3, i), (3, i), 'Helvetica-Bold')
        elif status == 'Warning':
            table_style.add('BACKGROUND', (3, i), (3, i), colors.HexColor('#fef3c7'))
            table_style.add('TEXTCOLOR', (3, i), (3, i), colors.HexColor('#d97706'))
            table_style.add('FONTNAME', (3, i), (3, i), 'Helvetica-Bold')
        elif status == 'Normal':
            table_style.add('BACKGROUND', (3, i), (3, i), colors.HexColor('#d1fae5'))
            table_style.add('TEXTCOLOR', (3, i), (3, i), colors.HexColor('#059669'))
            table_style.add('FONTNAME', (3, i), (3, i), 'Helvetica-Bold')

    table.setStyle(table_style)
    content.append(table)

    # Footer
    content.append(Spacer(1, 30))
    footer_text = "Generated by HealthSys - Patient Management System"
    content.append(Paragraph(footer_text, header_style))

    # Build PDF
    doc.build(content)

    # Prepare response
    buffer.seek(0)
    response = make_response(buffer.getvalue())
    response.headers['Content-Type'] = 'application/pdf'
    response.headers['Content-Disposition'] = f'attachment; filename={p.name.replace(" ", "_")}_report.pdf'

    return response

# ---------------- RUN ----------------
if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    app.run(debug=True)