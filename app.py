"""Aplicația Flask: paginile și rutele Study Planner."""
import calendar
import os
import secrets
from datetime import date, timedelta

from dotenv import load_dotenv
from flask import Flask, abort, flash, g, jsonify, redirect, render_template, request, session, url_for

import ai_client
import auth
import database as db
import planner
import stats
import storage
from flashcards import Deck, FlashcardError, parse_manual_cards
from quiz import Question, Quiz, QuizError, history, record_result

load_dotenv()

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


def load_secret_key():
    """Cheia pentru cookie-uri, generată o singură dată și păstrată în data/."""
    path = db.DATA_DIR / "secret_key.txt"
    db.DATA_DIR.mkdir(exist_ok=True)
    if not path.exists():
        path.write_text(secrets.token_hex(32), encoding="utf-8")
    return path.read_text(encoding="utf-8").strip()


app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET") or load_secret_key()
app.config["MAX_CONTENT_LENGTH"] = 15 * 1024 * 1024
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=365)

db.init_db()
storage.ensure_dirs()
storage.delete_files(auth.cleanup_old_guests())


def format_date(iso_date, long=False):
    try:
        day = date.fromisoformat(iso_date[:10])
    except (TypeError, ValueError):
        return iso_date or ""
    if long:
        return f"{day.day} {MONTHS[day.month - 1]} {day.year}"
    return f"{day.day} {MONTHS[day.month - 1][:3].lower()}"


def today_label():
    today = date.today()
    return f"{DAYS[today.weekday()]}, {today.day} {MONTHS[today.month - 1]} {today.year}"


def current_user_id():
    return g.user.id


def start_session(user_id):
    session.clear()
    session["uid"] = user_id
    session.permanent = True


def go_back(default_endpoint):
    return redirect(request.referrer or url_for(default_endpoint))


def safe_next_page(target):
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("dashboard")


@app.before_request
def load_user():
    if request.endpoint == "static":
        return

    user = None
    if "uid" in session:
        user = auth.User.get(session["uid"])

    if user is None:
        start_session(auth.create_guest())
        user = auth.User.get(session["uid"])
    elif session.get("last_visit") != date.today().isoformat():
        auth.touch(user.id)
        session["last_visit"] = date.today().isoformat()

    g.user = user


@app.context_processor
def template_globals():
    return {
        "nav": NAV,
        "today": date.today(),
        "today_label": today_label(),
        "fmt_date": format_date,
        "ai_ready": ai_client.is_configured(),
        "current_user": g.get("user"),
    }


@app.errorhandler(413)
def file_too_large(error):
    flash("Fișierul este prea mare (maximum 15 MB).", "error")
    return redirect(url_for("ai_zone"))


# Conturi

@app.route("/register", methods=["GET", "POST"])
def register():
    if not g.user.is_guest:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        form = request.form
        try:
            user_id = auth.register(form.get("username"), form.get("password"), form.get("password2"),
                                    form.get("display_name"), guest_id=g.user.id)
            start_session(user_id)
            flash("Contul a fost creat.", "ok")
            return redirect(url_for("dashboard"))
        except auth.AuthError as error:
            flash(str(error), "error")

    return render_template("auth.html", mode="register", form=request.form,
                           has_data=auth.guest_has_data(g.user.id))


@app.route("/login", methods=["GET", "POST"])
def login():
    if not g.user.is_guest:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        form = request.form
        try:
            user_id = auth.login(form.get("username"), form.get("password"), guest_id=g.user.id)
            start_session(user_id)
            user = auth.User.get(user_id)
            flash(f"Bine ai revenit, {user.display_name}!", "ok")
            return redirect(safe_next_page(request.args.get("next")))
        except auth.AuthError as error:
            flash(str(error), "error")

    return render_template("auth.html", mode="login", form=request.form,
                           has_data=auth.guest_has_data(g.user.id))


@app.post("/logout")
def logout():
    session.clear()
    flash("Te-ai deconectat.", "ok")
    return redirect(url_for("dashboard"))


@app.post("/account/name")
def account_name():
    try:
        auth.change_display_name(current_user_id(), request.form.get("display_name"))
        flash("Numele a fost schimbat.", "ok")
    except auth.AuthError as error:
        flash(str(error), "error")
    return go_back("dashboard")


# Panou

@app.route("/")
def dashboard():
    user_id = current_user_id()
    tasks = planner.list_tasks(user_id)
    decks = Deck.load_all(user_id)
    week = planner.week_overview(user_id)

    tasks_done = 0
    for task in tasks:
        if task.done:
            tasks_done += 1

    week_tasks = 0
    week_done = 0
    for day in week:
        week_tasks += day["tasks"]
        week_done += day["done"]
    week_progress = round(100 * week_done / week_tasks) if week_tasks else 0

    cards_to_review = 0
    for deck in decks:
        cards_to_review += len(deck.cards) - deck.known_count

    return render_template(
        "dashboard.html",
        tasks_done=tasks_done,
        tasks_pending=len(tasks) - tasks_done,
        plan=planner.today_plan(user_id),
        week=week,
        week_progress=week_progress,
        exams=planner.upcoming_exams(user_id)[:4],
        decks=decks[:3],
        to_review=cards_to_review,
        summary=stats.summary(history(user_id)),
        note=storage.get_note(user_id),
        docs_count=len(storage.list_documents(user_id)),
    )


@app.post("/note")
def save_note():
    storage.save_note(current_user_id(), request.form.get("text", ""))
    return redirect(url_for("dashboard"))


# Calendar

@app.route("/calendar")
def calendar_view():
    today = date.today()
    year = request.args.get("y", today.year, type=int)
    month = request.args.get("m", today.month, type=int)
    if month < 1 or month > 12 or year < 2000 or year > 2100:
        year, month = today.year, today.month

    if month == 1:
        previous_month = {"y": year - 1, "m": 12}
    else:
        previous_month = {"y": year, "m": month - 1}

    if month == 12:
        next_month = {"y": year + 1, "m": 1}
    else:
        next_month = {"y": year, "m": month + 1}

    upcoming = []
    past = []
    for exam in planner.list_exams(current_user_id()):
        if exam.days_left >= 0:
            upcoming.append(exam)
        else:
            past.append(exam)

    return render_template(
        "calendar.html",
        weeks=calendar.Calendar(firstweekday=0).monthdatescalendar(year, month),
        year=year,
        month=month,
        month_name=MONTHS[month - 1],
        prev=previous_month,
        next=next_month,
        events=planner.events_by_day(current_user_id()),
        exams=upcoming,
        past_exams=past[-3:],
        selected=request.args.get("d", today.isoformat()),
    )


@app.post("/exams/add")
def exam_add():
    form = request.form
    try:
        planner.add_exam(current_user_id(), form.get("title"), form.get("date"),
                         form.get("subject"), form.get("time"), form.get("notes"))
        flash("Examenul a fost adăugat în calendar.", "ok")
    except planner.PlannerError as error:
        flash(str(error), "error")
    return go_back("calendar_view")


@app.post("/exams/<exam_id>/delete")
def exam_delete(exam_id):
    planner.delete_exam(current_user_id(), exam_id)
    flash("Examenul a fost șters.", "ok")
    return go_back("calendar_view")


# Sarcini

@app.route("/todo")
def todo():
    show = request.args.get("show", "active")
    all_tasks = planner.list_tasks(current_user_id())

    done_count = 0
    tasks = []
    for task in all_tasks:
        if task.done:
            done_count += 1
        if show == "all" or (show == "done" and task.done) or (show == "active" and not task.done):
            tasks.append(task)

    total = len(all_tasks)
    progress = round(100 * done_count / total) if total else 0

    return render_template("todo.html", tasks=tasks, show=show, total=total, done=done_count,
                           progress=progress, subjects=planner.subjects(current_user_id()),
                           priorities=planner.PRIORITIES)


@app.post("/tasks/add")
def task_add():
    form = request.form
    try:
        planner.add_task(current_user_id(), form.get("title"), form.get("due"),
                         form.get("subject"), form.get("priority", "medium"))
        flash("Sarcina a fost adăugată.", "ok")
    except planner.PlannerError as error:
        flash(str(error), "error")
    return go_back("todo")


@app.post("/tasks/<task_id>/toggle")
def task_toggle(task_id):
    planner.toggle_task(current_user_id(), task_id)
    return go_back("todo")


@app.post("/tasks/<task_id>/delete")
def task_delete(task_id):
    planner.delete_task(current_user_id(), task_id)
    return go_back("todo")


# Asistent AI

@app.route("/ai")
def ai_zone():
    user_id = current_user_id()
    return render_template("ai.html", docs=storage.list_documents(user_id),
                           chat=storage.chat_history(user_id), selected=request.args.get("doc", ""))


@app.post("/ai/upload")
def ai_upload():
    try:
        document = storage.save_document(current_user_id(), request.files.get("document"),
                                         read_images=ai_client.read_images)
        flash(f"Documentul „{document['name']}” a fost încărcat ({document['words']} cuvinte).", "ok")
        return redirect(url_for("ai_zone", doc=document["id"]))
    except (storage.DocumentError, ai_client.AIError) as error:
        flash(str(error), "error")
        return redirect(url_for("ai_zone"))


@app.post("/ai/docs/<doc_id>/delete")
def ai_doc_delete(doc_id):
    storage.delete_document(current_user_id(), doc_id)
    flash("Documentul a fost șters.", "ok")
    return redirect(url_for("ai_zone"))


def create_deck_from_document(user_id, document, text, count):
    deck = Deck(ai_client.title_from_filename(document["name"]), source=document["name"])
    for card in ai_client.generate_flashcards(text, count):
        deck.add_card(card["front"], card["back"])
    deck.save(user_id)
    return deck


def create_quiz_from_document(user_id, document, text, count):
    questions = []
    for item in ai_client.generate_questions(text, count):
        questions.append(Question.from_dict(item))
    quiz = Quiz(ai_client.title_from_filename(document["name"]), questions, source=document["name"])
    quiz.save(user_id)
    return quiz


@app.post("/ai/generate")
def ai_generate():
    user_id = current_user_id()
    doc_id = request.form.get("doc_id", "")
    kind = request.form.get("kind", "quiz")
    count = request.form.get("count", 10, type=int)
    count = max(3, min(count, 25))

    document = storage.get_document(user_id, doc_id)
    if document is None:
        flash("Alege un document.", "error")
        return redirect(url_for("ai_zone"))

    try:
        text = storage.get_document_text(user_id, doc_id)
        if kind == "cards":
            deck = create_deck_from_document(user_id, document, text, count)
            flash(f"Am creat {len(deck.cards)} flashcarduri din „{document['name']}”.", "ok")
            return redirect(url_for("deck_study", deck_id=deck.id))

        quiz = create_quiz_from_document(user_id, document, text, count)
        flash(f"Am creat un quiz cu {len(quiz)} întrebări din „{document['name']}”.", "ok")
        return redirect(url_for("quiz_take", quiz_id=quiz.id))

    except (ai_client.AIError, storage.DocumentError, QuizError, FlashcardError) as error:
        flash(str(error), "error")
        return redirect(url_for("ai_zone", doc=doc_id))


@app.post("/api/chat")
def api_chat():
    user_id = current_user_id()
    data = request.get_json(silent=True) or {}
    message = (data.get("message") or "").strip()[:4000]
    doc_id = data.get("doc_id") or ""

    try:
        context = None
        if doc_id:
            context = storage.get_document_text(user_id, doc_id)
        answer = ai_client.chat(message, storage.chat_history(user_id), context)
    except (ai_client.AIError, storage.DocumentError) as error:
        return jsonify({"error": str(error)}), 400

    doc_name = ""
    if doc_id:
        doc_name = storage.get_document(user_id, doc_id)["name"]

    storage.add_chat(user_id, "user", message, doc_name)
    storage.add_chat(user_id, "assistant", answer)
    return jsonify({"answer": answer})


@app.post("/api/chat/clear")
def api_chat_clear():
    storage.clear_chat(current_user_id())
    return jsonify({"ok": True})


# Flashcarduri

@app.route("/flashcards")
def flashcards():
    return render_template("flashcards.html", decks=Deck.load_all(current_user_id()))


@app.post("/flashcards/new")
def deck_new():
    title = (request.form.get("title") or "").strip()[:60]
    try:
        if title == "":
            raise FlashcardError("Dă un nume pachetului.")
        deck = Deck(title, source="scris manual")
        for front, back in parse_manual_cards(request.form.get("cards")):
            deck.add_card(front, back)
        deck.save(current_user_id())
        flash(f"Pachetul „{title}” a fost creat.", "ok")
        return redirect(url_for("deck_study", deck_id=deck.id))
    except FlashcardError as error:
        flash(str(error), "error")
        return redirect(url_for("flashcards"))


@app.route("/flashcards/<deck_id>")
def deck_study(deck_id):
    deck = Deck.get(current_user_id(), deck_id)
    if deck is None:
        abort(404)

    mode = request.args.get("mode", "all")
    cards = []
    for card in deck.cards:
        if mode != "unknown" or not card["known"]:
            cards.append(card)

    return render_template("deck.html", deck=deck, cards=cards, mode=mode)


@app.post("/api/flashcards/<deck_id>/<card_id>")
def api_card_mark(deck_id, card_id):
    data = request.get_json(silent=True) or {}
    try:
        Deck.mark(current_user_id(), deck_id, card_id, data.get("known", False))
    except FlashcardError as error:
        return jsonify({"error": str(error)}), 404
    return jsonify({"ok": True})


@app.post("/flashcards/<deck_id>/reset")
def deck_reset(deck_id):
    Deck.reset(current_user_id(), deck_id)
    return redirect(url_for("deck_study", deck_id=deck_id))


@app.post("/flashcards/<deck_id>/delete")
def deck_delete(deck_id):
    Deck.delete(current_user_id(), deck_id)
    flash("Pachetul a fost șters.", "ok")
    return redirect(url_for("flashcards"))


# Quiz și progres

@app.route("/quiz")
def quizzes():
    results = history(current_user_id())
    latest = list(reversed(results))[:8]
    return render_template("quizzes.html", quizzes=Quiz.load_all(current_user_id()),
                           summary=stats.summary(results), history=latest)


@app.route("/quiz/<quiz_id>")
def quiz_take(quiz_id):
    quiz = Quiz.get(current_user_id(), quiz_id)
    if quiz is None:
        abort(404)
    return render_template("quiz_take.html", quiz=quiz, order=quiz.play_order())


@app.post("/quiz/<quiz_id>")
def quiz_submit(quiz_id):
    quiz = Quiz.get(current_user_id(), quiz_id)
    if quiz is None:
        abort(404)

    answers = {}
    for index in range(len(quiz)):
        answers[index] = request.form.get(f"q{index}", "")

    result = quiz.grade(answers)
    record_result(current_user_id(), quiz, result)
    return render_template("quiz_result.html", quiz=quiz, result=result)


@app.post("/quiz/<quiz_id>/delete")
def quiz_delete(quiz_id):
    Quiz.delete(current_user_id(), quiz_id)
    flash("Quiz-ul a fost șters.", "ok")
    return redirect(url_for("quizzes"))


if __name__ == "__main__":
    app.run(debug=True)
