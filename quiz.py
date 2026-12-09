"""quiz.py — clasele Question și Quiz, plus istoricul rezultatelor (în baza de date).

Formatul unei întrebări (stabilit între cele două module):
    {"question": "...", "options": ["A", "B", "C", "D"],
     "answer": "B", "chapter": "..."}
`answer` este textul variantei corecte și trebuie să fie printre `options`.
"""
import json
import random
from datetime import date

import database as db
from storage import new_id, now_iso


class QuizError(Exception):
    """Întrebare sau quiz invalid."""


class Question:
    def __init__(self, question, options, answer, chapter="General"):
        if not isinstance(question, str) or not question.strip():
            raise QuizError("Întrebarea este goală.")
        if (not isinstance(options, list) or len(options) != 4
                or not all(isinstance(o, str) and o.strip() for o in options)):
            raise QuizError("Fiecare întrebare trebuie să aibă exact 4 variante.")
        options = [o.strip() for o in options]
        if len(set(options)) != 4:
            raise QuizError("Variantele de răspuns trebuie să fie diferite.")
        if not isinstance(answer, str) or answer.strip() not in options:
            raise QuizError("Răspunsul corect nu se află printre variante.")

        self.question = question.strip()
        self.options = options
        self.answer = answer.strip()
        self.chapter = (chapter or "General").strip() or "General"

    def is_correct(self, choice):
        return (choice or "").strip() == self.answer

    def shuffled(self):
        """O copie cu variantele amestecate (răspunsul rămâne același text)."""
        opts = self.options[:]
        random.shuffle(opts)
        return Question(self.question, opts, self.answer, self.chapter)

    def to_dict(self):
        return {"question": self.question, "options": self.options,
                "answer": self.answer, "chapter": self.chapter}

    @classmethod
    def from_dict(cls, d):
        if not isinstance(d, dict):
            raise QuizError("Întrebarea nu are formatul corect.")
        try:
            return cls(d["question"], d["options"], d["answer"], d.get("chapter", "General"))
        except KeyError as e:
            raise QuizError(f"Lipsește câmpul {e} din întrebare.")


class Quiz:
    def __init__(self, title, questions, source="", quiz_id=None, created=None):
        if not questions:
            raise QuizError("Quiz-ul nu are nicio întrebare.")
        self.id = quiz_id or new_id()
        self.title = title
        self.questions = questions
        self.source = source
        self.created = created or now_iso()

    def __len__(self):
        return len(self.questions)

    def play_order(self):
        """Lista (index_original, întrebare_cu_variante_amestecate) în ordine aleatoare."""
        order = list(enumerate(self.questions))
        random.shuffle(order)
        return [(i, q.shuffled()) for i, q in order]

    def grade(self, answers):
        """answers = {index_original: varianta_aleasă}. Întoarce rezultatul complet."""
        results = []
        for i, q in enumerate(self.questions):
            chosen = answers.get(i, "")
            results.append({"question": q.question, "chosen": chosen, "answer": q.answer,
                            "chapter": q.chapter, "ok": q.is_correct(chosen)})
        score = sum(r["ok"] for r in results)
        return {"score": score, "total": len(results),
                "percent": round(100 * score / len(results)), "results": results}

    # ---- baza de date ----
    def save(self, user_id):
        statements = [("INSERT INTO quizzes (id, user_id, title, source, created) VALUES (?, ?, ?, ?, ?)",
                       (self.id, user_id, self.title, self.source, self.created))]
        for pos, q in enumerate(self.questions):
            statements.append((
                "INSERT INTO questions (quiz_id, position, question, options, answer, chapter) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (self.id, pos, q.question, json.dumps(q.options, ensure_ascii=False), q.answer, q.chapter)))
        db.execute_many(statements)

    @staticmethod
    def _from_row(row):
        qs = db.query("SELECT * FROM questions WHERE quiz_id = ? ORDER BY position", (row["id"],))
        questions = [Question(q["question"], json.loads(q["options"]), q["answer"], q["chapter"]) for q in qs]
        return Quiz(row["title"], questions, row["source"], row["id"], row["created"])

    @staticmethod
    def load_all(user_id):
        quizzes = []
        for row in db.query("SELECT * FROM quizzes WHERE user_id = ? ORDER BY created DESC", (user_id,)):
            try:
                quizzes.append(Quiz._from_row(row))
            except (QuizError, ValueError):
                continue          # sărim peste quiz-urile stricate
        return quizzes

    @staticmethod
    def get(user_id, quiz_id):
        row = db.query("SELECT * FROM quizzes WHERE id = ? AND user_id = ?", (quiz_id, user_id), one=True)
        return Quiz._from_row(row) if row else None

    @staticmethod
    def delete(user_id, quiz_id):
        db.execute("DELETE FROM quizzes WHERE id = ? AND user_id = ?", (quiz_id, user_id))


def record_result(user_id, quiz, result):
    """Salvează rezultatul în tabelul results (folosit de stats.py)."""
    wrong = [r["chapter"] for r in result["results"] if not r["ok"]]
    db.execute("INSERT INTO results (user_id, quiz_id, title, date, score, total, percent, wrong_chapters) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
               (user_id, quiz.id, quiz.title, date.today().isoformat(), result["score"],
                result["total"], result["percent"], json.dumps(wrong, ensure_ascii=False)))


def history(user_id):
    """Rezultatele utilizatorului, de la cel mai vechi la cel mai nou."""
    rows = db.query("SELECT * FROM results WHERE user_id = ? ORDER BY id", (user_id,))
    return [{**dict(r), "wrong_chapters": json.loads(r["wrong_chapters"])} for r in rows]
