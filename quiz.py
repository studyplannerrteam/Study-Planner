"""Întrebări, quiz-uri și istoricul rezultatelor."""
import json
import random
from datetime import date

import database as db
from storage import new_id, now


class QuizError(Exception):
    pass


class Question:
    def __init__(self, question, options, answer, chapter="General"):
        if not isinstance(question, str) or question.strip() == "":
            raise QuizError("Întrebarea este goală.")
        if not isinstance(options, list) or len(options) != 4:
            raise QuizError("Fiecare întrebare trebuie să aibă exact 4 variante.")

        clean_options = []
        for option in options:
            if not isinstance(option, str) or option.strip() == "":
                raise QuizError("O variantă de răspuns este goală.")
            clean_options.append(option.strip())

        if len(set(clean_options)) != 4:
            raise QuizError("Variantele de răspuns trebuie să fie diferite.")
        if not isinstance(answer, str) or answer.strip() not in clean_options:
            raise QuizError("Răspunsul corect nu se află printre variante.")

        self.question = question.strip()
        self.options = clean_options
        self.answer = answer.strip()
        self.chapter = (chapter or "").strip() or "General"

    def is_correct(self, choice):
        return (choice or "").strip() == self.answer

    def shuffled(self):
        options = self.options.copy()
        random.shuffle(options)
        return Question(self.question, options, self.answer, self.chapter)

    def to_dict(self):
        return {"question": self.question, "options": self.options, "answer": self.answer, "chapter": self.chapter}

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            raise QuizError("Întrebarea nu are formatul corect.")
        for key in ["question", "options", "answer"]:
            if key not in data:
                raise QuizError(f"Lipsește câmpul „{key}” din întrebare.")
        return cls(data["question"], data["options"], data["answer"], data.get("chapter", "General"))


class Quiz:
    def __init__(self, title, questions, source="", quiz_id=None, created=None):
        if len(questions) == 0:
            raise QuizError("Quiz-ul nu are nicio întrebare.")
        self.id = quiz_id or new_id()
        self.title = title
        self.questions = questions
        self.source = source
        self.created = created or now()

    def __len__(self):
        return len(self.questions)

    def play_order(self):
        """Întrebările în ordine aleatoare, fiecare cu indexul ei original."""
        order = []
        for index, question in enumerate(self.questions):
            order.append((index, question.shuffled()))
        random.shuffle(order)
        return order

    def grade(self, answers):
        results = []
        score = 0
        for index, question in enumerate(self.questions):
            chosen = answers.get(index, "")
            correct = question.is_correct(chosen)
            if correct:
                score += 1
            results.append({
                "question": question.question,
                "chosen": chosen,
                "answer": question.answer,
                "chapter": question.chapter,
                "ok": correct,
            })

        total = len(self.questions)
        return {"score": score, "total": total, "percent": round(100 * score / total), "results": results}

    def save(self, user_id):
        statements = [(
            "INSERT INTO quizzes (id, user_id, title, source, created) VALUES (?, ?, ?, ?, ?)",
            (self.id, user_id, self.title, self.source, self.created),
        )]
        for position, q in enumerate(self.questions):
            options = json.dumps(q.options, ensure_ascii=False)
            statements.append((
                "INSERT INTO questions (quiz_id, position, question, options, answer, chapter) VALUES (?, ?, ?, ?, ?, ?)",
                (self.id, position, q.question, options, q.answer, q.chapter),
            ))
        db.execute_many(statements)

    @staticmethod
    def from_row(row):
        questions = []
        for q in db.query("SELECT * FROM questions WHERE quiz_id = ? ORDER BY position", (row["id"],)):
            questions.append(Question(q["question"], json.loads(q["options"]), q["answer"], q["chapter"]))
        return Quiz(row["title"], questions, row["source"], row["id"], row["created"])

    @staticmethod
    def load_all(user_id):
        quizzes = []
        for row in db.query("SELECT * FROM quizzes WHERE user_id = ? ORDER BY created DESC", (user_id,)):
            try:
                quizzes.append(Quiz.from_row(row))
            except (QuizError, ValueError):
                continue
        return quizzes

    @staticmethod
    def get(user_id, quiz_id):
        row = db.query_one("SELECT * FROM quizzes WHERE id = ? AND user_id = ?", (quiz_id, user_id))
        if row is None:
            return None
        return Quiz.from_row(row)

    @staticmethod
    def delete(user_id, quiz_id):
        db.execute("DELETE FROM quizzes WHERE id = ? AND user_id = ?", (quiz_id, user_id))


def record_result(user_id, quiz, result):
    wrong_chapters = []
    for item in result["results"]:
        if not item["ok"]:
            wrong_chapters.append(item["chapter"])

    db.execute(
        "INSERT INTO results (user_id, quiz_id, title, date, score, total, percent, wrong_chapters) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (user_id, quiz.id, quiz.title, date.today().isoformat(), result["score"], result["total"],
         result["percent"], json.dumps(wrong_chapters, ensure_ascii=False)),
    )


def history(user_id):
    """Rezultatele utilizatorului, de la cel mai vechi la cel mai nou."""
    results = []
    for row in db.query("SELECT * FROM results WHERE user_id = ? ORDER BY id", (user_id,)):
        item = dict(row)
        item["wrong_chapters"] = json.loads(row["wrong_chapters"])
        results.append(item)
    return results
