
import calendar as pycal
import os
import secrets
from datetime import date, timedelta
from urllib.parse import urlparse

from dotenv import load_dotenv

load_dotenv()

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)

import ai_client
import auth
import database as db
import planner
import stats
import storage
from flashcards import Deck, FlashcardError, parse_manual_cards
from quiz import Question, Quiz, QuizError, history, record_result


def load_secret_key():
    """Cheia care semnează cookie-ul de sesiune. Se generează o singură dată și se păstrează,
    altfel la fiecare repornire toți utilizatorii ar fi deconectați."""
    if os.getenv("FLASK_SECRET"):
        return os.getenv("FLASK_SECRET")
    path = db.DATA_DIR / "secret_key.txt"
    db.DATA_DIR.mkdir(exist_ok=True)
    if not path.exists():
        path.write_text(secrets.token_hex(32), encoding="utf-8")
    return path.read_text(encoding="utf-8").strip()


app = Flask(__name__)
app.secret_key = load_secret_key()
app.config["MAX_CONTENT_LENGTH"] = 15 * 1024 * 1024          # 15 MB per document
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=365)  # browserul ține minte utilizatorul

db.init_db()
storage.ensure_dirs()
storage.delete_files(auth.cleanup_old_guests())

MONTHS = ["Ianuarie", "Februarie", "Martie", "Aprilie", "Mai", "Iunie", "Iulie",
          "August", "Septembrie", "Octombrie", "Noiembrie", "Decembrie"]
DAYS = ["Luni", "Marți", "Miercuri", "Joi", "Vineri", "Sâmbătă", "Duminică"]

NAV = [
    ("dashboard", "Panou", "home", []),
    ("calendar_view", "Calendar", "calendar", []),
    ("todo", "Sarcini", "check", []),
    ("ai_zone", "Asistent AI", "spark", []),
    ("flashcards", "Flashcarduri", "cards", ["deck_study"]),
    ("quizzes", "Quiz & progres", "quiz", ["quiz_take", "quiz_submit"]),
]


# ------------------------------------------------- utilizatorul curent -----

@app.before_request
def load_user():
    """Găsește utilizatorul din cookie. Dacă nu există, creează un profil de vizitator."""
    if request.endpoint == "static":
        return
    user = auth.User.get(session.get("uid")) if session.get("uid") else None
    if user is None:
        session.clear()
        session["uid"] = auth.create_guest()
        session.permanent = True
        user = auth.User.get(session["uid"])
    elif not session.get("seen_today") == date.today().isoformat():
        auth.touch(user.id)                
        session["seen_today"] = date.today().isoformat()
    g.user = user


def uid():
    return g.user.id


def safe_next(target):
    """Permite redirecționarea doar în interiorul aplicației (nu spre alte site-uri)."""
    if target and not urlparse(target).netloc and target.startswith("/"):
        return target
    return url_for("dashboard")


def fmt_date(iso, long=False):
    try:
        d = date.fromisoformat(iso[:10])
    except (TypeError, ValueError):
        return iso or ""
    month = MONTHS[d.month - 1] if long else MONTHS[d.month - 1][:3].lower()
    return f"{d.day} {month}" + (f" {d.year}" if long else "")


@app.context_processor
def inject_globals():
    today = date.today()
    return {"nav": NAV, "today": today, "fmt_date": fmt_date, "ai_ready": ai_client.is_configured(),
            "current_user": getattr(g, "user", None),
            "today_label": f"{DAYS[today.weekday()]}, {today.day} {MONTHS[today.month - 1]} {today.year}"}


@app.errorhandler(413)
def too_large(_):
    flash("Fișierul este prea mare (maximum 15 MB).", "error")
    return redirect(url_for("ai_zone"))


# ---------------------------------------------------------------- Conturi -----

@app.route("/register", methods=["GET", "POST"])
def register():
    if not g.user.is_guest:
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        f = request.form
        try:
            user_id = auth.register(f.get("username"), f.get("password"), f.get("password2"),
                                    f.get("display_name"), guest_id=g.user.id)
            session.clear()
            session["uid"] = user_id
            session.permanent = True
            flash("Contul a fost creat. Tot ce ai lucrat ca vizitator a rămas în cont.", "ok")
            return redirect(url_for("dashboard"))
        except auth.AuthError as e:
            flash(str(e), "error")
    return render_template("auth.html", mode="register", form=request.form,
                           has_data=auth.guest_has_data(g.user.id))


@app.route("/login", methods=["GET", "POST"])
def login():
    if not g.user.is_guest:
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        f = request.form
        try:
            had_data = auth.guest_has_data(g.user.id)
            user_id = auth.login(f.get("username"), f.get("password"), guest_id=g.user.id)
            session.clear()
            session["uid"] = user_id
            session.permanent = True
            user = auth.User.get(user_id)
            flash(f"Bine ai revenit, {user.display_name}!" +
                  (" Am mutat în cont și ce ai lucrat ca vizitator." if had_data else ""), "ok")
            return redirect(safe_next(request.args.get("next")))
        except auth.AuthError as e:
            flash(str(e), "error")
    return render_template("auth.html", mode="login", form=request.form,
                           has_data=auth.guest_has_data(g.user.id))


@app.post("/logout")
def logout():
    session.clear()            # la următoarea pagină primește un profil nou, gol, de vizitator
    flash("Te-ai deconectat. Acum folosești aplicația ca vizitator.", "ok")
    return redirect(url_for("dashboard"))


@app.post("/account/name")
def account_name():
    try:
        auth.change_display_name(uid(), request.form.get("display_name"))
        flash("Numele a fost schimbat.", "ok")
    except auth.AuthError as e:
        flash(str(e), "error")
    return redirect(request.referrer or url_for("dashboard"))


# ---------------------------------------------------------------- Panou -----

@app.route("/")
def dashboard():
    tasks = planner.list_tasks(uid())
    done = sum(t.done for t in tasks)
    decks = Deck.load_all(uid())
    week = planner.week_overview(uid())
    week_tasks = sum(d["tasks"] for d in week)
    week_done = sum(d["done"] for d in week)
    return render_template(
        "dashboard.html",
        tasks_done=done, tasks_pending=len(tasks) - done,
        plan=planner.today_plan(uid()), week=week,
        week_progress=round(100 * week_done / week_tasks) if week_tasks else 0,
        exams=planner.upcoming_exams(uid())[:4],
        decks=decks[:3], to_review=sum(len(d.cards) - d.known_count for d in decks),
        summary=stats.summary(history(uid())),
        note=storage.get_note(uid()),
        docs_count=len(storage.list_documents(uid())),
    )


@app.post("/note")
def save_note():
    storage.save_note(uid(), request.form.get("text", ""))
    return redirect(url_for("dashboard"))


# ------------------------------------------------------------- Calendar -----

@app.route("/calendar")
def calendar_view():
    today = date.today()
    year = request.args.get("y", today.year, type=int)
    month = request.args.get("m", today.month, type=int)
    if not 1 <= month <= 12 or not 2000 <= year <= 2100:
        year, month = today.year, today.month

    prev_y, prev_m = (year - 1, 12) if month == 1 else (year, month - 1)
    next_y, next_m = (year + 1, 1) if month == 12 else (year, month + 1)
    all_exams = planner.list_exams(uid())

    return render_template(
        "calendar.html",
        weeks=pycal.Calendar(firstweekday=0).monthdatescalendar(year, month),
        year=year, month=month, month_name=MONTHS[month - 1],
        prev={"y": prev_y, "m": prev_m}, next={"y": next_y, "m": next_m},
        events=planner.events_by_day(uid()),
        exams=[e for e in all_exams if e.days_left >= 0],
        past_exams=[e for e in all_exams if e.days_left < 0][-3:],
        selected=request.args.get("d", today.isoformat()),
    )


@app.post("/exams/add")
def exam_add():
    f = request.form
    try:
        planner.add_exam(uid(), f.get("title"), f.get("date"), f.get("subject"), f.get("time"), f.get("notes"))
        flash("Examenul a fost adăugat în calendar.", "ok")
    except planner.PlannerError as e:
        flash(str(e), "error")
    return redirect(request.referrer or url_for("calendar_view"))


@app.post("/exams/<exam_id>/delete")
def exam_delete(exam_id):
    planner.delete_exam(uid(), exam_id)
    flash("Examenul a fost șters.", "ok")
    return redirect(request.referrer or url_for("calendar_view"))


# -------------------------------------------------------------- Sarcini -----

@app.route("/todo")
def todo():
    show = request.args.get("show", "active")
    all_tasks = planner.list_tasks(uid())
    total, done = len(all_tasks), sum(t.done for t in all_tasks)
    if show == "active":
        tasks = [t for t in all_tasks if not t.done]
    elif show == "done":
        tasks = [t for t in all_tasks if t.done]
    else:
        tasks = all_tasks
    return render_template("todo.html", tasks=tasks, show=show, total=total, done=done,
                           progress=round(100 * done / total) if total else 0,
                           subjects=planner.subjects(uid()), priorities=planner.PRIORITIES)


@app.post("/tasks/add")
def task_add():
    f = request.form
    try:
        planner.add_task(uid(), f.get("title"), f.get("due"), f.get("subject"), f.get("priority", "medium"))
        flash("Sarcina a fost adăugată.", "ok")
    except planner.PlannerError as e:
        flash(str(e), "error")
    return redirect(request.referrer or url_for("todo"))


@app.post("/tasks/<task_id>/toggle")
def task_toggle(task_id):
    planner.toggle_task(uid(), task_id)
    return redirect(request.referrer or url_for("todo"))


@app.post("/tasks/<task_id>/delete")
def task_delete(task_id):
    planner.delete_task(uid(), task_id)
    return redirect(request.referrer or url_for("todo"))


# ---------------------------------------------------------- Asistent AI -----

@app.route("/ai")
def ai_zone():
    return render_template("ai.html", docs=storage.list_documents(uid()),
                           chat=storage.chat_history(uid()), selected=request.args.get("doc", ""))


@app.post("/ai/upload")
def ai_upload():
    try:
        meta = storage.save_document(uid(), request.files.get("document"))
        flash(f"Documentul „{meta['name']}” a fost încărcat ({meta['words']} cuvinte).", "ok")
        return redirect(url_for("ai_zone", doc=meta["id"]))
    except storage.DocumentError as e:
        flash(str(e), "error")
        return redirect(url_for("ai_zone"))


@app.post("/ai/docs/<doc_id>/delete")
def ai_doc_delete(doc_id):
    storage.delete_document(uid(), doc_id)
    flash("Documentul a fost șters.", "ok")
    return redirect(url_for("ai_zone"))


@app.post("/ai/generate")
def ai_generate():
    doc_id = request.form.get("doc_id", "")
    kind = request.form.get("kind", "quiz")
    count = max(3, min(request.form.get("count", 10, type=int), 25))
    meta = storage.get_document(uid(), doc_id)
    if meta is None:
        flash("Alege un document.", "error")
        return redirect(url_for("ai_zone"))
    title = ai_client.title_from_text(meta["name"])

    try:
        text = storage.get_document_text(uid(), doc_id)
        if kind == "cards":
            deck = Deck(title, source=meta["name"])
            for c in ai_client.generate_flashcards(text, count):
                deck.add_card(c["front"], c["back"])
            deck.save(uid())
            flash(f"Am creat {len(deck.cards)} flashcarduri din „{meta['name']}”.", "ok")
            return redirect(url_for("deck_study", deck_id=deck.id))

        questions = [Question.from_dict(q) for q in ai_client.generate_questions(text, count)]
        quiz = Quiz(title, questions, source=meta["name"])
        quiz.save(uid())
        flash(f"Am creat un quiz cu {len(quiz)} întrebări din „{meta['name']}”.", "ok")
        return redirect(url_for("quiz_take", quiz_id=quiz.id))
    except (ai_client.AIError, storage.DocumentError, QuizError, FlashcardError) as e:
        flash(str(e), "error")
        return redirect(url_for("ai_zone", doc=doc_id))


@app.post("/api/chat")
def api_chat():
    data = request.get_json(silent=True) or {}
    message = (data.get("message") or "").strip()[:4000]
    doc_id = data.get("doc_id") or ""
    try:
        context = storage.get_document_text(uid(), doc_id) if doc_id else None
        answer = ai_client.chat(message, storage.chat_history(uid()), context)
    except (ai_client.AIError, storage.DocumentError) as e:
        return jsonify({"error": str(e)}), 400

    doc = storage.get_document(uid(), doc_id) if doc_id else None
    storage.add_chat(uid(), "user", message, doc["name"] if doc else "")
    storage.add_chat(uid(), "assistant", answer)
    return jsonify({"answer": answer})


@app.post("/api/chat/clear")
def api_chat_clear():
    storage.clear_chat(uid())
    return jsonify({"ok": True})


# --------------------------------------------------------- Flashcarduri -----

@app.route("/flashcards")
def flashcards():
    return render_template("flashcards.html", decks=Deck.load_all(uid()))


@app.post("/flashcards/new")
def deck_new():
    title = (request.form.get("title") or "").strip()[:60]
    try:
        if not title:
            raise FlashcardError("Dă un nume pachetului.")
        deck = Deck(title, source="scris manual")
        for front, back in parse_manual_cards(request.form.get("cards")):
            deck.add_card(front, back)
        deck.save(uid())
        flash(f"Pachetul „{title}” a fost creat.", "ok")
        return redirect(url_for("deck_study", deck_id=deck.id))
    except FlashcardError as e:
        flash(str(e), "error")
        return redirect(url_for("flashcards"))


@app.route("/flashcards/<deck_id>")
def deck_study(deck_id):
    deck = Deck.get(uid(), deck_id) or abort(404)
    mode = request.args.get("mode", "all")
    cards = [c for c in deck.cards if mode != "unknown" or not c["known"]]
    return render_template("deck.html", deck=deck, cards=cards, mode=mode)


@app.post("/api/flashcards/<deck_id>/<card_id>")
def api_card_mark(deck_id, card_id):
    try:
        Deck.mark(uid(), deck_id, card_id, (request.get_json(silent=True) or {}).get("known", False))
    except FlashcardError as e:
        return jsonify({"error": str(e)}), 404
    return jsonify({"ok": True})


@app.post("/flashcards/<deck_id>/reset")
def deck_reset(deck_id):
    Deck.reset(uid(), deck_id)
    return redirect(url_for("deck_study", deck_id=deck_id))


@app.post("/flashcards/<deck_id>/delete")
def deck_delete(deck_id):
    Deck.delete(uid(), deck_id)
    flash("Pachetul a fost șters.", "ok")
    return redirect(url_for("flashcards"))


# ------------------------------------------------------- Quiz & progres -----

@app.route("/quiz")
def quizzes():
    hist = history(uid())
    return render_template("quizzes.html", quizzes=Quiz.load_all(uid()),
                           summary=stats.summary(hist), history=hist[::-1][:8])


@app.route("/quiz/<quiz_id>")
def quiz_take(quiz_id):
    quiz = Quiz.get(uid(), quiz_id) or abort(404)
    return render_template("quiz_take.html", quiz=quiz, order=quiz.play_order())


@app.post("/quiz/<quiz_id>")
def quiz_submit(quiz_id):
    quiz = Quiz.get(uid(), quiz_id) or abort(404)
    answers = {i: request.form.get(f"q{i}", "") for i in range(len(quiz))}
    result = quiz.grade(answers)
    record_result(uid(), quiz, result)
    return render_template("quiz_result.html", quiz=quiz, result=result)


@app.post("/quiz/<quiz_id>/delete")
def quiz_delete(quiz_id):
    Quiz.delete(uid(), quiz_id)
    flash("Quiz-ul a fost șters.", "ok")
    return redirect(url_for("quizzes"))


if __name__ == "__main__":
    print("\n  Study Planner rulează pe  http://127.0.0.1:5000\n")
    app.run(debug=True)
