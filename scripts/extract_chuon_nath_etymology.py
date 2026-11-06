import sqlite3
import re
import os

DB_PATH = os.getenv("DB_PATH", "chuon_nath_fts.db")


def extract_etymologies():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    print(
        f"🔍 Scanning Chuon Nath definitions in {DB_PATH} for Sanskrit/Pali etymological roots..."
    )

    # Fetch dictionary entries
    cursor.execute("SELECT id, headword, definition FROM dictionary")
    rows = cursor.fetchall()

    extracted_count = 0

    for row in rows:
        lex_id, headword, definition = row[0], row[1], row[2]
        if not definition:
            continue

        # Match patterns like (សំ. dharma) or [សំ. ಧರ್ಮ] or similar linguistic markers
        # Example pattern: looking for Sanskrit (សំ.) or Pali (បា.) indicators followed by root text
        sa_match = re.search(
            r"\((?:សំ\.|សំស្រ្កឹត)\s*([a-zA-Zឯ-៛\u1780-\u17FF]+)", definition
        )
        pi_match = re.search(
            r"\((?:បា\.|បាលី)\s*([a-zA-Zឯ-៛\u1780-\u17FF]+)", definition
        )

        lang_code = None
        root_text = None

        if sa_match:
            lang_code = "sa"
            root_text = sa_match.group(1).strip()
        elif pi_match:
            lang_code = "pi"
            root_text = pi_match.group(1).strip()

        if root_text and lang_code:
            # 1. Insert or get etymological root
            cursor.execute(
                """
                INSERT OR IGNORE INTO etymological_roots (lemma_original, transliteration, language_code)
                VALUES (?, ?, ?)
            """,
                (root_text, root_text.lower(), lang_code),
            )

            cursor.execute(
                "SELECT id FROM etymological_roots WHERE transliteration = ? AND language_code = ?",
                (root_text.lower(), lang_code),
            )
            root_id = cursor.fetchone()[0]

            # 2. Link edge to dictionary entry
            cursor.execute(
                """
                INSERT OR IGNORE INTO etymology_edges (source_root_id, target_lexicon_id, relation_type, confidence_score)
                VALUES (?, ?, 'borrowing', 0.95)
            """,
                (root_id, lex_id),
            )

            extracted_count += 1

    conn.commit()
    conn.close()
    print(
        f"✅ Successfully extracted and linked {extracted_count} etymological relationships!"
    )


if __name__ == "__main__":
    extract_etymologies()
