"""Pachete de flashcarduri."""
import database as db
from storage import new_id, now


class FlashcardError(Exception):
    pass


class Deck:
    def __init__(self, title, cards=None, source="", deck_id=None, created=None):
        self.id = deck_id or new_id()
        self.title = title
        self.cards = cards or []
        self.source = source
        self.created = created or now()

    @property
    def known_count(self):
        count = 0
        for card in self.cards:
            if card["known"]:
                count += 1
        return count

    @property
    def progress(self):
        if len(self.cards) == 0:
            return 0
        return round(100 * self.known_count / len(self.cards))

    def add_card(self, front, back):
        front = (front or "").strip()
        back = (back or "").strip()
        if front == "" or back == "":
            raise FlashcardError("Un cartonaș are nevoie de față și spate.")
        card = {"id": new_id(), "front": front, "back": back, "known": False}
        self.cards.append(card)
        return card

    def save(self, user_id):
        if len(self.cards) == 0:
            raise FlashcardError("Pachetul nu are niciun cartonaș.")

        statements = [(
            "INSERT INTO decks (id, user_id, title, source, created) VALUES (?, ?, ?, ?, ?)",
            (self.id, user_id, self.title, self.source, self.created),
        )]
        for position, card in enumerate(self.cards):
            statements.append((
                "INSERT INTO cards (id, deck_id, front, back, known, position) VALUES (?, ?, ?, ?, ?, ?)",
                (card["id"], self.id, card["front"], card["back"], int(card["known"]), position),
            ))
        db.execute_many(statements)

    @staticmethod
    def from_row(row):
        cards = []
        for c in db.query("SELECT * FROM cards WHERE deck_id = ? ORDER BY position", (row["id"],)):
            cards.append({"id": c["id"], "front": c["front"], "back": c["back"], "known": c["known"] == 1})
        return Deck(row["title"], cards, row["source"], row["id"], row["created"])

    @staticmethod
    def load_all(user_id):
        decks = []
        for row in db.query("SELECT * FROM decks WHERE user_id = ? ORDER BY created DESC", (user_id,)):
            decks.append(Deck.from_row(row))
        return decks

    @staticmethod
    def get(user_id, deck_id):
        row = db.query_one("SELECT * FROM decks WHERE id = ? AND user_id = ?", (deck_id, user_id))
        if row is None:
            return None
        return Deck.from_row(row)

    @staticmethod
    def mark(user_id, deck_id, card_id, known):
        if Deck.get(user_id, deck_id) is None:
            raise FlashcardError("Pachetul nu există.")
        db.execute("UPDATE cards SET known = ? WHERE id = ? AND deck_id = ?", (int(bool(known)), card_id, deck_id))

    @staticmethod
    def reset(user_id, deck_id):
        if Deck.get(user_id, deck_id) is not None:
            db.execute("UPDATE cards SET known = 0 WHERE deck_id = ?", (deck_id,))

    @staticmethod
    def delete(user_id, deck_id):
        db.execute("DELETE FROM decks WHERE id = ? AND user_id = ?", (deck_id, user_id))


def parse_manual_cards(text):
    """Transformă rândurile de forma „față | spate” în perechi (față, spate)."""
    pairs = []
    lines = (text or "").splitlines()
    for number, line in enumerate(lines, start=1):
        if line.strip() == "":
            continue
        if "|" not in line:
            raise FlashcardError(f"Rândul {number} nu are separatorul „|”.")
        front, back = line.split("|", 1)
        if front.strip() == "" or back.strip() == "":
            raise FlashcardError(f"Rândul {number} are o parte goală.")
        pairs.append((front.strip(), back.strip()))

    if len(pairs) == 0:
        raise FlashcardError("Scrie cel puțin un cartonaș.")
    return pairs
