import sqlite3
import os
from flask import Flask, render_template, request, redirect, url_for, flash
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime, date

app = Flask(__name__)
app.config['SECRET_KEY'] = 'my_secure_finance_key_2026'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///finance_v4.db'
db = SQLAlchemy(app)

login_manager = LoginManager()
login_manager.login_view = 'login'
login_manager.init_app(app)

# --- نموذج البيانات ---
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password = db.Column(db.String(100), nullable=False)
    debts = db.relationship('Debt', backref='owner', lazy=True)
    cards = db.relationship('Card', backref='owner', lazy=True)

class Card(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)

class Debt(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    card_name = db.Column(db.String(50), nullable=False)
    title = db.Column(db.String(100), nullable=False)
    original_amount = db.Column(db.Float, nullable=False, default=0.0) 
    amount = db.Column(db.Float, nullable=False) 
    debt_type = db.Column(db.String(20)) 
    months = db.Column(db.Integer, default=1)
    paid_this_month = db.Column(db.Float, default=0.0)
    date_added = db.Column(db.Date, nullable=True, default=date.today)
    payment_note = db.Column(db.Text, nullable=True, default="")
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)

# --- تحديث قاعدة البيانات تلقائياً ---
def update_db_schema():
    db_path = 'finance_v4.db'
    if not os.path.exists(db_path):
        db_path = os.path.join(app.instance_path, 'finance_v4.db')

    if os.path.exists(db_path):
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(debt)")
        columns = [column[1] for column in cursor.fetchall()]
        
        if 'original_amount' not in columns:
            cursor.execute('ALTER TABLE debt ADD COLUMN original_amount FLOAT DEFAULT 0.0')
        if 'debt_type' not in columns:
            cursor.execute('ALTER TABLE debt ADD COLUMN debt_type VARCHAR(20) DEFAULT "دفع عادي"')
        if 'payment_note' not in columns:
            cursor.execute('ALTER TABLE debt ADD COLUMN payment_note TEXT DEFAULT ""')
        if 'paid_this_month' not in columns:
            cursor.execute('ALTER TABLE debt ADD COLUMN paid_this_month FLOAT DEFAULT 0.0')
            
        conn.commit()
        conn.close()

@app.context_processor
def inject_functions():
    return dict(max=max, min=min, int=int, round=round)

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# --- المسارات (Routes) ---

@app.route('/')
@login_required
def index():
    user_cards = Card.query.filter_by(user_id=current_user.id).all()
    card_list = [c.name for c in user_cards]
    selected_card = request.args.get('card', 'all' if card_list else None)
    page = request.args.get('page', 1, type=int)

    today = date.today()
    first_day_of_current_month = date(today.year, today.month, 1)

    grand_monthly_total = 0
    grand_full_total = 0
    all_user_debts = Debt.query.filter_by(user_id=current_user.id).all()
    
    for d in all_user_debts:
        grand_full_total += d.amount
        if d.date_added < first_day_of_current_month:
            if d.debt_type == 'قسط':
                inst = (d.original_amount / d.months) if d.months > 0 else 0
                grand_monthly_total += max(inst - d.paid_this_month, 0)
            else:
                grand_monthly_total += max(d.amount - d.paid_this_month, 0)

    if selected_card == 'all':
        debts_query = Debt.query.filter_by(user_id=current_user.id)
        monthly_total = grand_monthly_total
        full_total = grand_full_total
    else:
        debts_query = Debt.query.filter_by(user_id=current_user.id, card_name=selected_card)
        monthly_total = 0
        full_total = 0
        for d in debts_query.all():
            full_total += d.amount
            if d.date_added < first_day_of_current_month:
                if d.debt_type == 'قسط':
                    inst = (d.original_amount / d.months) if d.months > 0 else 0
                    monthly_total += max(inst - d.paid_this_month, 0)
                else:
                    monthly_total += max(d.amount - d.paid_this_month, 0)

    pagination = debts_query.order_by(Debt.date_added.desc()).paginate(page=page, per_page=10, error_out=False)
    debts = pagination.items

    return render_template('index.html', 
                           debts=debts, pagination=pagination, card_list=card_list, 
                           debts_all=all_user_debts,
                           selected_card=selected_card, monthly_total=monthly_total,
                           full_total=full_total, grand_monthly_total=grand_monthly_total,
                           grand_full_total=grand_full_total,
                           name=current_user.username, today_date=today.strftime('%Y-%m-%d'))

@app.route('/add', methods=['POST'])
@login_required
def add():
    card_sel = request.form.get('card_select')
    card_name = request.form.get('card_name_manual').strip() if card_sel == 'other' else card_sel
    date_str = request.form.get('date_added')
    
    # القيمة المدخلة عند الإضافة لأول مرة
    amount_val = float(request.form['amount'])

    new_debt = Debt(
        card_name=card_name,
        title=request.form['title'],
        amount=amount_val,            # المتبقي (يبدأ بكامل القيمة)
        original_amount=amount_val,   # المبلغ الأصلي (يُثبت هنا)
        debt_type=request.form['debt_type'],
        months=int(request.form.get('months', 1)) if request.form['debt_type'] == 'قسط' else 1,
        date_added=datetime.strptime(date_str, '%Y-%m-%d').date() if date_str else date.today(),
        user_id=current_user.id
    )
    db.session.add(new_debt)
    db.session.commit()
    return redirect(url_for('index', card=card_name))

@app.route('/pay/<int:id>', methods=['POST'])
@login_required
def pay_debt(id):
    debt = Debt.query.filter_by(id=id, user_id=current_user.id).first_or_404()
    paid_amount = float(request.form.get('paid_amount', 0))
    
    # التعديل: نجمع المبلغ في خانة "مدفوع هذا الشهر"
    # ولا نخصمه من amount الأصلي الآن
    debt.paid_this_month += paid_amount
    
    date_now = datetime.now().strftime("%Y-%m-%d")
    log = f"✅ {date_now}: استلام مبلغ {paid_amount:,.2f} ج.م (تحت الحساب)"
    debt.payment_note = (log + "\n" + (debt.payment_note or "")).strip()
    
    db.session.commit()
    return redirect(url_for('index', card=debt.card_name))

@app.route('/pay_full_card/<string:card_name>', methods=['POST'])
@login_required
def pay_full_card(card_name):
    total_paid = float(request.form.get('total_paid_amount', 0))
    if total_paid <= 0: return redirect(url_for('index', card=card_name))

    debts = Debt.query.filter_by(card_name=card_name, user_id=current_user.id).order_by(Debt.date_added.asc()).all()
    remaining_payment = total_paid
    
    for d in debts:
        if remaining_payment <= 0: break
        if d.amount <= remaining_payment:
            remaining_payment -= d.amount
            db.session.delete(d)
        else:
            payment_for_this_debt = remaining_payment
            d.amount -= remaining_payment
            remaining_payment = 0
            date_now = datetime.now().strftime("%Y-%m-%d")
            log = f"⚡ {date_now}: سداد سريع جزئي بقيمة {payment_for_this_debt:,.2f}"
            d.payment_note = (log + "\n" + (d.payment_note or "")).strip()

    db.session.commit()
    return redirect(url_for('index', card=card_name))


@app.route('/confirm_month/<int:id>', methods=['POST'])
@login_required
def confirm_month(id):
    debt = Debt.query.filter_by(id=id, user_id=current_user.id).first_or_404()
    # الخصم الحقيقي من المبلغ الكلي
    debt.amount -= debt.paid_this_month
    # تصفير عداد الشهر
    debt.paid_this_month = 0
    # إنقاص شهور الأقساط
    if debt.debt_type == 'قسط' and debt.months > 0:
        debt.months -= 1
    
    if debt.amount <= 0.01:
        db.session.delete(debt)
    
    db.session.commit()
    flash(f'تم اعتماد ترحيل المبالغ لـ {debt.title}')
    return redirect(url_for('index', card=debt.card_name))


@app.route('/edit/<int:id>', methods=['GET', 'POST'])
@login_required
def edit(id):
    debt = Debt.query.filter_by(id=id, user_id=current_user.id).first_or_404()
    if request.method == 'POST':
        # إذا عدلت المبلغ من صفحة التعديل، سنعتبره تعديلاً للمبلغ الأصلي والمتبقي معاً
        new_val = float(request.form['amount'])
        debt.title = request.form['title']
        debt.amount = new_val
        debt.original_amount = new_val # تحديث الأصل ليتناسب مع التعديل اليدوي
        debt.debt_type = request.form['debt_type']
        debt.months = int(request.form.get('months', 1)) if debt.debt_type == 'قسط' else 1
        db.session.commit()
        return redirect(url_for('index', card=debt.card_name))
    return render_template('edit.html', debt=debt)

@app.route('/delete/<int:id>')
@login_required
def delete(id):
    debt = Debt.query.get_or_404(id)
    card = debt.card_name
    db.session.delete(debt)
    db.session.commit()
    return redirect(url_for('index', card=card))

@app.route('/add_card', methods=['POST'])
@login_required
def add_card():
    card_name = request.form.get('new_card_name').strip()
    if card_name and not Card.query.filter_by(name=card_name, user_id=current_user.id).first():
        db.session.add(Card(name=card_name, user_id=current_user.id))
        db.session.commit()
    return redirect(url_for('index', card=card_name))

@app.route('/delete_card/<string:card_name>')
@login_required
def delete_card(card_name):
    Debt.query.filter_by(card_name=card_name, user_id=current_user.id).delete()
    Card.query.filter_by(name=card_name, user_id=current_user.id).delete()
    db.session.commit()
    return redirect(url_for('index'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        user = User.query.filter_by(username=request.form['username']).first()
        if user and check_password_hash(user.password, request.form['password']):
            login_user(user)
            return redirect(url_for('index'))
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        pw = generate_password_hash(request.form['password'], method='pbkdf2:sha256')
        db.session.add(User(username=request.form['username'], password=pw))
        db.session.commit()
        return redirect(url_for('login'))
    return render_template('register.html')

@app.route('/logout')
def logout():
    logout_user()
    return redirect(url_for('login'))

if __name__ == '__main__':
    with app.app_context():
        update_db_schema()
        db.create_all()
    app.run(host='0.0.0.0', port=5000, debug=True)