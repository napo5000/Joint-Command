"""Portrait references shared by the card and member displays."""
import re


def breed_portrait(data):
    # Some breed headers supply {portrait %port} through a macro argument.
    match=re.search(r'\{portrait\s+"?([^"\s{}]+)',data,re.I)
    if not match:
        match=re.search(r'\bport\(\s*"?([^"\s()]+)',data,re.I)
    return match[1].lower() if match else None
