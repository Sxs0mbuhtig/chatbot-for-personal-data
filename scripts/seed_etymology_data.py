import sqlite3
import os

DB_PATH = os.getenv("DB_PATH", "chuon_nath_fts.db")


def seed_etymology():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    print(f"🌱 Seeding etymological roots and edges into {DB_PATH}...")

    # 1. Insert Sample Sanskrit / Pali Roots (ignoring if already present)
    cursor.execute("""
        INSERT OR IGNORE INTO etymological_roots (lemma_original, transliteration, language_code, gloss_definition)
        VALUES 
        ('धर्म', 'dharma', 'sa', 'cosmic order, law, duty'),
        ('धम्म', 'dhamma', 'pi', 'teachings of the Buddha, truth'),
        ('विद्या', 'vidya', 'sa', 'knowledge, science, learning')
    """)
    conn.commit()

    # Get inserted/existing root IDs
    cursor.execute("SELECT id, transliteration FROM etymological_roots")
    roots = {row[1]: row[0] for row in cursor.fetchall()}
    print(f"✅ Available roots: {roots}")

    # 2. Inspect dictionary table and create an edge
    cursor.execute("SELECT id, headword FROM dictionary LIMIT 5;")
    entries = cursor.fetchall()
    print(f"🔍 Sample dictionary entries: {entries}")

    if entries and "dharma" in roots:
        target_id = entries[0][0]
        headword = entries[0][1]

        # Insert edge linking root to the dictionary entry
        cursor.execute(
            """
            INSERT INTO etymology_edges (source_root_id, source_lexicon_id, target_lexicon_id, relation_type, morphological_note, confidence_score)
            VALUES (?, NULL, ?, 'borrowing', 'Direct Sanskrit loanword into Khmer', 1.0)
        """,
            (roots["dharma"], target_id),
        )
        conn.commit()
        print(
            f"🔗 Linked root 'dharma' (ID {roots['dharma']}) to dictionary entry ID {target_id} ('{headword}')"
        )

    conn.close()
    print("✨ Seeding completed successfully!")


if __name__ == "__main__":
    seed_etymology()
