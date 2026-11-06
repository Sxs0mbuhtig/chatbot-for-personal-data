import sqlite3


def init_etymology_tables(conn: sqlite3.Connection):
    cursor = conn.cursor()
    cursor.executescript("""
        PRAGMA foreign_keys = ON;

        CREATE TABLE IF NOT EXISTS etymological_roots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lemma_original TEXT NOT NULL,
            transliteration TEXT NOT NULL,
            language_code TEXT NOT NULL,
            gloss_definition TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_roots_translit ON etymological_roots(transliteration);
        CREATE INDEX IF NOT EXISTS idx_roots_lang ON etymological_roots(language_code);

        CREATE TABLE IF NOT EXISTS etymology_edges (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_root_id INTEGER,
            source_lexicon_id INTEGER,
            target_lexicon_id INTEGER NOT NULL,
            relation_type TEXT NOT NULL,
            morphological_note TEXT,
            confidence_score REAL DEFAULT 1.0,
            FOREIGN KEY (source_root_id) REFERENCES etymological_roots(id) ON DELETE CASCADE,
            FOREIGN KEY (source_lexicon_id) REFERENCES lexicon_entries(id) ON DELETE CASCADE,
            FOREIGN KEY (target_lexicon_id) REFERENCES lexicon_entries(id) ON DELETE CASCADE,
            CHECK (
                (source_root_id IS NOT NULL AND source_lexicon_id IS NULL) OR
                (source_root_id IS NULL AND source_lexicon_id IS NOT NULL)
            )
        );

        CREATE INDEX IF NOT EXISTS idx_edges_target ON etymology_edges(target_lexicon_id);
        CREATE INDEX IF NOT EXISTS idx_edges_source_root ON etymology_edges(source_root_id);
        CREATE INDEX IF NOT EXISTS idx_edges_source_lex ON etymology_edges(source_lexicon_id);
    """)
    conn.commit()
