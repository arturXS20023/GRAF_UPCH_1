import os, json, calendar
from datetime import datetime, date, time, timedelta
from io import BytesIO
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, flash, abort, send_file
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import case
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.enums import TA_CENTER

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-this-secret-before-public-deploy")
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get("DATABASE_URL", "sqlite:///graf_upch.sqlite").replace("postgres://","postgresql://",1)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["REMEMBER_COOKIE_DURATION"] = timedelta(days=30)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("COOKIE_SECURE","0") == "1"
db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message = "Войдите в систему, чтобы продолжить."
login_manager.login_message_category = "warning"

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(10), nullable=False, default="staff")
    full_name = db.Column(db.String(160), nullable=False)
    position = db.Column(db.String(160), default="")
    phone = db.Column(db.String(80), default="")
    telegram = db.Column(db.String(100), default="")
    active = db.Column(db.Boolean, default=True)

class Assignment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(240), nullable=False)
    kind = db.Column(db.String(10), nullable=False, default="shoot")
    event_date = db.Column(db.Date, nullable=False)
    departure = db.Column(db.String(10), default="")
    start_time = db.Column(db.String(10), default="")
    return_time = db.Column(db.String(10), default="")
    tasks = db.Column(db.Text, default="")
    people_ids = db.Column(db.Text, default="[]")
    people_extra = db.Column(db.Text, default="")
    responsible = db.Column(db.String(160), default="")
    car = db.Column(db.String(200), default="")
    driver = db.Column(db.String(160), default="")
    address = db.Column(db.String(500), default="")
    status = db.Column(db.String(20), default="pending")
    created_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))

def admin_required(fn):
    @wraps(fn)
    @login_required
    def wrapped(*args, **kwargs):
        if current_user.role != "admin": abort(403)
        return fn(*args, **kwargs)
    return wrapped

def seed_accounts():
    if User.query.count() == 0:
        file = os.environ.get("INITIAL_USERS_FILE", "initial_accounts.json")
        if os.path.exists(file):
            try:
                users = json.loads(open(file, encoding="utf-8").read())
                for item in users:
                    db.session.add(User(username=item["username"], password_hash=generate_password_hash(item["password"]),
                        role=item["role"], full_name=item.get("full_name", item["username"])))
                db.session.commit()
            except Exception:
                db.session.rollback()
                app.logger.exception("Не удалось создать начальные аккаунты")

with app.app_context():
    db.create_all()
    seed_accounts()

@app.route("/login", methods=["GET","POST"])
def login():
    if current_user.is_authenticated: return redirect(url_for("index"))
    if request.method == "POST":
        user = User.query.filter_by(username=request.form.get("username","").strip(), active=True).first()
        if user and check_password_hash(user.password_hash, request.form.get("password","")):
            login_user(user, remember=bool(request.form.get("remember")))
            return redirect(url_for("index"))
        flash("Неверный логин или пароль.", "error")
    return render_template("login.html")

@app.get("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))

def people_choices():
    return User.query.filter_by(active=True).order_by(User.full_name).all()

@app.route("/")
@login_required
def index():
    chosen = request.args.get("date", date.today().isoformat())
    try: selected = date.fromisoformat(chosen)
    except ValueError: selected = date.today()
    mode = request.args.get("view","day")
    if mode == "week":
        start = selected - timedelta(days=selected.weekday())
        end = start + timedelta(days=6)
    else:
        start = selected
        end = selected
    q = Assignment.query.filter(Assignment.event_date.between(start,end), Assignment.status=="approved")
    events = q.order_by(Assignment.event_date, case((Assignment.kind=="info",1),else_=0), Assignment.start_time, Assignment.departure).all()
    pending = Assignment.query.filter_by(status="pending").order_by(Assignment.event_date).all() if current_user.role=="admin" else []
    return render_template("index.html", events=events, pending=pending, selected=selected, start=start, end=end, mode=mode, people=people_choices())

@app.route("/assignment/new", methods=["GET","POST"])
@login_required
def assignment_new():
    if request.method=="POST":
        event = Assignment(title=request.form["title"].strip(), kind=request.form.get("kind","shoot"),
            event_date=date.fromisoformat(request.form["event_date"]), departure=request.form.get("departure",""),
            start_time=request.form.get("start_time",""), return_time=request.form.get("return_time",""),
            tasks=request.form.get("tasks",""), people_ids=json.dumps(request.form.getlist("people_ids")),
            people_extra=request.form.get("people_extra",""), responsible=request.form.get("responsible",""),
            car=request.form.get("car",""), driver=request.form.get("driver",""), address=request.form.get("address",""),
            status="approved" if current_user.role=="admin" else "pending", created_by=current_user.id)
        db.session.add(event); db.session.commit()
        flash("Запись добавлена в график." if event.status=="approved" else "Заявка отправлена администратору на подтверждение.", "success")
        return redirect(url_for("index", date=event.event_date.isoformat()))
    return render_template("assignment_form.html", event=None, people=people_choices())

@app.route("/assignment/<int:event_id>/edit", methods=["GET","POST"])
@login_required
def assignment_edit(event_id):
    event=db.get_or_404(Assignment,event_id)
    if current_user.role!="admin" and event.created_by!=current_user.id: abort(403)
    if current_user.role!="admin" and event.status!="pending": abort(403)
    if request.method=="POST":
        event.title=request.form["title"].strip(); event.kind=request.form.get("kind","shoot")
        event.event_date=date.fromisoformat(request.form["event_date"]); event.departure=request.form.get("departure","")
        event.start_time=request.form.get("start_time",""); event.return_time=request.form.get("return_time","")
        event.tasks=request.form.get("tasks",""); event.people_ids=json.dumps(request.form.getlist("people_ids"))
        event.people_extra=request.form.get("people_extra",""); event.responsible=request.form.get("responsible","")
        event.car=request.form.get("car",""); event.driver=request.form.get("driver",""); event.address=request.form.get("address","")
        db.session.commit(); flash("Изменения сохранены.","success"); return redirect(url_for("index",date=event.event_date.isoformat()))
    return render_template("assignment_form.html", event=event, people=people_choices())

@app.post("/assignment/<int:event_id>/approve")
@admin_required
def approve(event_id):
    e=db.get_or_404(Assignment,event_id); e.status="approved"; db.session.commit()
    flash("Заявка опубликована.","success"); return redirect(url_for("index"))

@app.post("/assignment/<int:event_id>/delete")
@admin_required
def delete(event_id):
    e=db.get_or_404(Assignment,event_id); db.session.delete(e); db.session.commit()
    flash("Запись удалена.","success"); return redirect(url_for("index"))

@app.route("/employees", methods=["GET","POST"])
@login_required
def employees():
    if request.method=="POST":
        if current_user.role!="admin": abort(403)
        username=request.form["username"].strip()
        if User.query.filter_by(username=username).first():
            flash("Такой логин уже существует.","error")
        else:
            db.session.add(User(username=username,password_hash=generate_password_hash(request.form["password"]),
                role="staff",full_name=request.form["full_name"],position=request.form.get("position",""),
                phone=request.form.get("phone",""),telegram=request.form.get("telegram","")))
            db.session.commit(); flash("Сотрудник добавлен.","success")
        return redirect(url_for("employees"))
    return render_template("employees.html", people=people_choices())

@app.route("/account", methods=["GET","POST"])
@login_required
def account():
    if request.method=="POST":
        if not check_password_hash(current_user.password_hash,request.form.get("old_password","")):
            flash("Текущий пароль указан неверно.","error")
        elif len(request.form.get("new_password",""))<10:
            flash("Новый пароль должен содержать не менее 10 символов.","error")
        elif request.form.get("new_password")!=request.form.get("confirm_password"):
            flash("Новые пароли не совпадают.","error")
        else:
            current_user.password_hash=generate_password_hash(request.form["new_password"]); db.session.commit()
            flash("Пароль изменён.","success")
        return redirect(url_for("account"))
    return render_template("account.html")

@app.get("/month.pdf")
@login_required
def month_pdf():
    try: y=int(request.args.get("year",date.today().year)); m=int(request.args.get("month",date.today().month))
    except ValueError: abort(400)
    if m < 1 or m > 12: abort(400)
    first=date(y,m,1); last=date(y,m,calendar.monthrange(y,m)[1])
    rows=Assignment.query.filter(Assignment.event_date.between(first,last),Assignment.status=="approved").order_by(
        Assignment.event_date,case((Assignment.kind=="info",1),else_=0),Assignment.start_time).all()
    by_day={}
    for e in rows: by_day.setdefault(e.event_date,[]).append(e)
    buf=BytesIO(); doc=SimpleDocTemplate(buf,pagesize=landscape(A4),rightMargin=18,leftMargin=18,topMargin=20,bottomMargin=20)
    pdfmetrics.registerFont(TTFont("DejaVu", os.path.join(app.root_path,"static","DejaVuSans.ttf")))
    pdfmetrics.registerFont(TTFont("DejaVu-Bold", os.path.join(app.root_path,"static","DejaVuSans-Bold.ttf")))
    styles=getSampleStyleSheet()
    title=ParagraphStyle("TitleRu",parent=styles["Title"],fontName="DejaVu-Bold",fontSize=15,alignment=TA_CENTER)
    head=ParagraphStyle("HeadRu",parent=styles["BodyText"],fontName="DejaVu-Bold",fontSize=7,alignment=TA_CENTER)
    cell=ParagraphStyle("CellRu",parent=styles["BodyText"],fontName="DejaVu",fontSize=5.8,leading=7)
    days=["ПОНЕДЕЛЬНИК","ВТОРНИК","СРЕДА","ЧЕТВЕРГ","ПЯТНИЦА","СУББОТА","ВОСКРЕСЕНЬЕ"]
    months_ru=["","ЯНВАРЬ","ФЕВРАЛЬ","МАРТ","АПРЕЛЬ","МАЙ","ИЮНЬ","ИЮЛЬ","АВГУСТ","СЕНТЯБРЬ","ОКТЯБРЬ","НОЯБРЬ","ДЕКАБРЬ"]
    story=[Paragraph(f"ГРАФИК — {months_ru[m]} {y}",title),Spacer(1,8)]
    cal=calendar.Calendar(firstweekday=0)
    weeks=cal.monthdatescalendar(y,m)
    data=[[Paragraph(d,head) for d in days]]
    for week in weeks:
        line=[]
        for day in week:
            if day.month!=m:
                line.append(Paragraph("",cell)); continue
            parts=[f"<b>{day.day}</b>"]
            for e in by_day.get(day,[]):
                color="#2878b9" if e.kind=="info" else "#25834b"
                label="ДЛЯ ИНФОРМАЦИИ" if e.kind=="info" else "СЪЁМКА"
                tm=(e.start_time or e.departure or "")
                snippet=f'<font color="{color}"><b>{label}</b> {tm} {e.title}</font>'
                if e.tasks: snippet += f"<br/>{e.tasks[:150]}"
                if e.responsible: snippet += f"<br/><i>Отв.: {e.responsible}</i>"
                parts.append(snippet)
            line.append(Paragraph("<br/>".join(parts),cell))
        data.append(line)
    table=Table(data,colWidths=[(A4[1]-36)/7]*7,rowHeights=[20]+[None]*len(weeks),repeatRows=1)
    table.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#e6edf2")),
        ("GRID",(0,0),(-1,-1),.45,colors.HexColor("#9aa5aa")),("VALIGN",(0,0),(-1,-1),"TOP"),
        ("LEFTPADDING",(0,0),(-1,-1),4),("RIGHTPADDING",(0,0),(-1,-1),4),
        ("TOPPADDING",(0,0),(-1,-1),4),("BOTTOMPADDING",(0,0),(-1,-1),4)]))
    story.append(table); doc.build(story); buf.seek(0)
    return send_file(buf,mimetype="application/pdf",as_attachment=True,download_name=f"graf_{y}_{m:02d}.pdf")

@app.errorhandler(403)
def forbidden(e): return render_template("error.html",message="Недостаточно прав для этого действия."),403

@app.template_filter('from_json')
def from_json_filter(value):
    try: return json.loads(value or '[]')
    except Exception: return []
app.jinja_env.globals['timedelta'] = timedelta

if __name__=="__main__":
    app.run(debug=True)
