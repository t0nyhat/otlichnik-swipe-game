from flask import Flask, request, make_response, render_template, redirect, url_for, flash, jsonify
from flasgger import Swagger
import sqlite3
import uuid
import os
from functools import wraps
from datetime import datetime

app = Flask(__name__)
swagger = Swagger(app, template_file='swagger.yaml')
app.secret_key = os.getenv('SECRET_KEY')
DB = 'game.db'
ADMIN_PASSWORD = os.getenv('ADMIN_PASS')

# --- Database init ---
def get_db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    db = get_db()
    c = db.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS keys (
            keyID TEXT PRIMARY KEY,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            used_by TEXT UNIQUE
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS scores (
            userID TEXT,
            keyID TEXT,
            name TEXT,
            score INTEGER,
            date TEXT,
            PRIMARY KEY (userID, keyID)
        )
    ''')
    db.commit()

init_db()

# --- Helpers ---
def check_key(userID, keyID):
    db = get_db(); c = db.cursor()
    c.execute('SELECT used_by FROM keys WHERE keyID = ?', (keyID,))
    row = c.fetchone()
    if not row:
        return False
    if row['used_by'] and row['used_by'] != userID:
        return False
    if not row['used_by']:
        c.execute('UPDATE keys SET used_by = ? WHERE keyID = ?', (userID, keyID))
        db.commit()
    return True

# --- Routes ---
@app.before_request
def identify():
    userID = request.cookies.get('userID')
    if not userID:
        userID = str(uuid.uuid4())
        resp = make_response(redirect(request.path))
        resp.set_cookie('userID', userID, max_age=60*60*24*365)
        return resp

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/tech')
def tech():
    return render_template('tech.html')

@app.route('/submit', methods=['POST'])
def submit_score():
    userID = request.cookies.get('userID')
    keyID = request.cookies.get('keyID')
    score = int(request.form.get('score', 0))
        # сначала пробуем взять пользовательское имя из куки
    name_cookie = request.cookies.get('username')
    if name_cookie:
        name = name_cookie
    else:
        name = f"User_{userID[:8]}"
    if keyID and not check_key(userID, keyID):
        return 'Invalid key', 400
    db = get_db(); c = db.cursor()
    c.execute('SELECT score FROM scores WHERE userID=? AND keyID IS ?', (userID, keyID))
    row = c.fetchone()
    now = datetime.utcnow().isoformat()
    if row:
        if score > row['score']:
            c.execute('UPDATE scores SET score=? WHERE userID=? AND keyID IS ?', (score, userID, keyID))
    else:
        c.execute(
            'INSERT INTO scores(userID,keyID,name,score,date) VALUES(?,?,?,?,?)',
            (userID, keyID, name, score, now)
        )
    db.commit()
    return 'OK', 200

@app.route('/set_key', methods=['POST'])
def set_key():
    userID = request.cookies.get('userID')
    key = request.form.get('key')
    if not key or not check_key(userID, key):
        return 'Invalid key', 400
    resp = make_response('OK')
    resp.set_cookie('keyID', key, max_age=60*60*24*365)
    return resp, 200

@app.route('/leaderboard')
def leaderboard():
    use_key = request.args.get('withKey') == '1'
    api     = request.args.get('api') == '1'
    db = get_db(); c = db.cursor()
    if use_key:
        c.execute(
          'SELECT name, score FROM scores WHERE keyID IS NOT NULL '
          'ORDER BY score DESC, date ASC LIMIT 10'
        )
    else:
        c.execute(
          'SELECT name, score FROM scores WHERE keyID IS NULL '
          'ORDER BY score DESC, date ASC LIMIT 10'
        )
    rows = c.fetchall()

    if api:
        return jsonify([{'name': r['name'], 'score': r['score']} for r in rows])

    cookie_name = request.cookies.get('username')
    if not cookie_name:
        cookie_name = "User_" + request.cookies.get('userID','')[:8]
    return render_template(
        'leaderboard.html',
        rows=rows,
        use_key=use_key,
        cookie_user=cookie_name
    )

@app.route('/rank')
def rank():

    userID = request.cookies.get('userID')
    keyID = request.cookies.get('keyID') 
    rank = 0
    total = 0

    db = get_db()
    c = db.cursor()
    if keyID:
        c.execute('SELECT * FROM scores WHERE keyID IS NOT NULL ORDER BY score DESC , date ASC ')
    else:
        c.execute('SELECT * FROM scores WHERE keyID IS NULL ORDER BY score DESC , date ASC ')
    
    for i in c.fetchall():
        total = total+1
        if i['userID'] == userID:
            rank=total
    return jsonify({'rank': rank, 'total': total})

@app.route('/leaderboard.html')
def leaderboard_html():
    # redirect old .html path
    return redirect(url_for('leaderboard'))

# --- Admin ---
def check_admin(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        auth = request.authorization
        if not auth or auth.password != ADMIN_PASSWORD:
            return app.response_class(
                'Login required', 401,
                {'WWW-Authenticate': 'Basic realm="Login"'}
            )
        return f(*args, **kwargs)
    return wrapper

@app.route('/admin')
@check_admin
def admin_panel():
    db = get_db(); c = db.cursor()
    c.execute('SELECT keys.keyID, keys.created_at, keys.used_by, scores.name  FROM keys LEFT JOIN scores ON keys.used_by=scores.userID')
    keys = c.fetchall()
    return render_template('admin.html', keys=keys)

@app.route('/admin/generate', methods=['POST'])
@check_admin
def gen_key():
    newkey = str(uuid.uuid4()).split('-')[0]
    db = get_db(); c = db.cursor()
    c.execute('INSERT INTO keys(keyID) VALUES(?)', (newkey,))
    db.commit()
    flash(f'Generated key: {newkey}')
    return redirect(url_for('admin_panel'))

@app.route('/key_leaderboard')
def key_leaderboard():
    db = get_db()
    c = db.cursor()
    c.execute('SELECT name, score FROM scores WHERE keyID IS NOT NULL ORDER BY score DESC LIMIT 10')
    rows = c.fetchall()
    cookie_user = "User_" + request.cookies.get('userID', '')[:8]
    return render_template('key_leaderboard.html', rows=rows, cookie_user=cookie_user)

@app.route('/set_name', methods=['POST'])
def set_name():
    userID = request.cookies.get('userID')
    new_name = request.form.get('name', '').strip()
    if not userID or not new_name:
        return 'Bad Request', 400

    db = get_db()
    c  = db.cursor()
    # обновляем имя во всех записях этого пользователя (с ключом или без)
    c.execute(
        'UPDATE scores SET name = ? WHERE userID = ? ',
        (new_name, userID)
    )
    db.commit()

    # возвращаем ответ и устанавливаем куку на клиенте
    resp = make_response('OK')
    resp.set_cookie('username', new_name, max_age=60*60*24*365, path='/')
    return resp, 200

if __name__ == '__main__':
    app.run(debug=True)