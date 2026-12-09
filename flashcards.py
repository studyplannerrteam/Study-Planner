"""flashcards.py — pachete de flashcarduri (Deck) cu cartonașe față/spate, în baza de date."""
import database as db
from storage import new_id, now_iso


class FlashcardError(Exception):
    pass


class Deck:
    def __init__(self, title, cards=None, source="", deck_id=None, created=None):
        self.id = deck_id or new_id()
        self.title = title
        self.cards = cards or []      # [{"id", "front", "back", "known"}]
        self.source = source
        self.created = created or now_iso()

    @property
    def known_count(self):
        return sum(1 for c in self.cards if c["known"])

    @property
    def progress(self):
        return round(100 * self.known_count / len(self.cards)) if self.cards else 0

    def add_card(self, front, back):
        front, back = (front or "").strip(), (back or "").strip()
        if not front or not back:
            raise FlashcardError("Un cartonaș are nevoie de față și spate.")
        card = {"id": new_id(), "front": front, "back": back, "known": False}
        self.cards.append(card)
        return card

    # ---- baza de date ----
    def save(self, user_id):
        """Salvează un pachet NOU împreună cu toate cartonașele lui."""
        if not self.cards:
            raise FlashcardError("Pachetul nu are niciun cartonaș.")
        statements = [("INSERT INTO decks (id, user_id, title, source, created) VALUES (?, ?, ?, ?, ?)",
                       (self.id, user_id, self.title, self.source, self.created))]
        for pos, c in enumerate(self.cards):
            statements.append(("INSERT INTO cards (id, deck_id, front, back, known, position) "
                               "VALUES (?, ?, ?, ?, ?, ?)",
                               (c["id"], self.id, c["front"], c["back"], int(c["known"]), pos)))
        db.execute_many(statements)

    @staticmethod
    def _from_row(row):
        cards = [{"id": c["id"], "front": c["front"], "back": c["back"], "known": bool(c["known"])}
                 for c in db.query("SELECT * FROM cards WHERE deck_id = ? ORDER BY position", (row["id"],))]
        return Deck(row["title"], cards, row["source"], row["id"], row["created"])

    @staticmethod
    def load_all(user_id):
        rows = db.query("SELECT * FROM decks WHERE user_id = ? ORDER BY created DESC", (user_id,))
        return [Deck._from_row(r) for r in rows]

    @staticmethod
    def get(user_id, deck_id):
        row = db.query("SELECT * FROM decks WHERE id = ? AND user_id = ?", (deck_id, user_id), one=True)
        return Deck._from_row(row) if row else None

    @staticmethod
    def mark(user_id, deck_id, card_id, known):
        """Marchează un cartonaș ca știut / neștiut (doar dacă pachetul e al utilizatorului)."""
        if Deck.get(user_id, deck_id) is None:
            raise FlashcardError("Pachetul nu există.")
        db.execute("UPDATE cards SET known = ? WHERE id = ? AND deck_id = ?",
                   (int(bool(known)), card_id, deck_id))

    @staticmethod
    def reset(user_id, deck_id):
        if Deck.get(user_id, deck_id):
            db.execute("UPDATE cards SET known = 0 WHERE deck_id = ?", (deck_id,))

    @staticmethod
    def delete(user_id, deck_id):
        db.execute("DELETE FROM decks WHERE id = ? AND user_id = ?", (deck_id, user_id))


def parse_manual_cards(text):
    """Transformă rânduri de forma 'față | spate' în perechi (față, spate)."""
    pairs = []
    for line_no, line in enumerate((text or "").splitlines(), start=1):
        if not line.strip():
            continue
        if "|" not in line:
            raise FlashcardError(f"Rândul {line_no} nu are separatorul „|”.")
        front, back = line.split("|", 1)
        if not front.strip() or not back.strip():
            raise FlashcardError(f"Rândul {line_no} are o parte goală.")
        pairs.append((front.strip(), back.strip()))
    if not pairs:
        raise FlashcardError("Scrie cel puțin un cartonaș.")
    return pairs
