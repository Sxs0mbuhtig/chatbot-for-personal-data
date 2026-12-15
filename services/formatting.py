from utils.formatting import clean_khmer as _canon_clean_khmer
from utils.formatting import format_document as _canon_format_document


def clean_khmer(*args, **kwargs):
    return _canon_clean_khmer(*args, **kwargs)


def format_document(*args, **kwargs):
    return _canon_format_document(*args, **kwargs)
