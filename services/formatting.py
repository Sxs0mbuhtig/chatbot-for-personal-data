from utils.formatting import clean_khmer as _canon_clean_khmer, format_document as _canon_format_document
import re
import urllib.parse
import unicodedata2 as unicodedata


def clean_khmer(*args, **kwargs):
    return _canon_clean_khmer(*args, **kwargs)


def format_document(*args, **kwargs):
    return _canon_format_document(*args, **kwargs)
