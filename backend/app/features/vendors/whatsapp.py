"""WhatsApp click-to-chat: the shopkeeper taps the link and sends the prepared message himself."""

import re
from urllib.parse import quote as urlquote


def wa_link(phone: str | None, text: str) -> str | None:
    digits = re.sub(r"\D", "", phone or "")
    if not 10 <= len(digits) <= 15:
        return None
    return f"https://wa.me/{digits}?text={urlquote(text, safe='')}"
