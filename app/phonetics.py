"""
Khmer Phonological Rules Engine for IPA Transcription Generation (Phase 2.3)
Handles consonant series classification, vowel shifts, subscript (cheung) stacking, and coda mapping.
"""

# Consonant Series Classification
# Series 1 (High/Voiceless base historically): affects vowel realization differently than Series 2
SERIES_1_CONSONANTS = {
    "ក": {"ipa": "k", "series": 1, "inherent_vowel": "ɑː"},
    "ខ": {"ipa": "kʰ", "series": 1, "inherent_vowel": "ɑː"},
    "គ": {"ipa": "k", "series": 2, "inherent_vowel": "ɔː"},
    "ឃ": {"ipa": "kʰ", "series": 2, "inherent_vowel": "ɔː"},
    "ង": {"ipa": "ŋ", "series": 2, "inherent_vowel": "ɔː"},
    "ច": {"ipa": "c", "series": 1, "inherent_vowel": "aː"},
    "ឆ": {"ipa": "cʰ", "series": 1, "inherent_vowel": "aː"},
    "ជ": {"ipa": "c", "series": 2, "inherent_vowel": "ɔː"},
    "ឈ": {"ipa": "cʰ", "series": 2, "inherent_vowel": "ɔː"},
    "ញ": {"ipa": "ɲ", "series": 2, "inherent_vowel": "ɔː"},
    # Add full consonant inventory as needed...
}

# Vowel Signs (Dependent Vowels) mapping
DEPENDENT_VOWELS = {
    "ា": {"series_1": "aː", "series_2": "ɨə"},
    "ិ": {"series_1": "e", "series_2": "i"},
    "ី": {"series_1": "əj", "series_2": "iː"},
    "ុ": {"series_1": "o", "series_2": "u"},
    "ូ": {"series_1": "ou", "series_2": "uː"},
}

# Subscript marker
CHEUNG_SIGN = "្"


class KhmerPhoneticsEngine:
    def __init__(self):
        self.consonants = SERIES_1_CONSONANTS
        self.vowels = DEPENDENT_VOWELS

    def transcribe(self, word: str) -> str:
        """
        Transforms a Khmer orthographic word into an approximate IPA transcription string.
        """
        if not word:
            return ""

        ipa_tokens = []
        i = 0
        n = len(word)

        while i < n:
            char = word[i]

            # Check for consonant
            if char in self.consonants:
                c_data = self.consonants[char]
                series = c_data["series"]
                onset = c_data["ipa"]

                # Look ahead for subscript consonant (Cheung)
                next_i = i + 1
                if (
                    next_i < n
                    and word[next_i] == CHEUNG_SIGN
                    and next_i + 1 < n
                    and word[next_i + 1] in self.consonants
                ):
                    sub_char = word[next_i + 1]
                    sub_onset = self.consonants[sub_char]["ipa"]
                    onset = f"{onset}.{sub_onset}"
                    i += 2  # skip cheung and sub consonant

                # Look ahead for dependent vowel sign
                vowel_ipa = c_data["inherent_vowel"]
                if i + 1 < n and word[i + 1] in self.vowels:
                    v_char = word[i + 1]
                    v_data = self.vowels[v_char]
                    vowel_ipa = (
                        v_data["series_1"] if series == 1 else v_data["series_2"]
                    )
                    i += 1

                ipa_tokens.append(f"{onset}{vowel_ipa}")
            else:
                # Fallback for punctuation, numbers, or unmapped characters
                ipa_tokens.append(char)

            i += 1

        return "".join(ipa_tokens)


# Singleton instance for application use
phonetics_engine = KhmerPhoneticsEngine()
