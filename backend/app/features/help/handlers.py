from app.agent.registry import handler
from app.agent.types import Ctx, Reply

HELP_EN = (
    "<b>StockSense</b> keeps your stock for you.\n"
    "• Send your stock list or sales export (PDF, Excel, CSV or photos).\n"
    "• Say or type what you sold or received: <i>PCM 12, ORS 8 bika</i>.\n"
    "• Ask: <i>ORS ka kitna stock hai?</i>\n"
    "• Every morning at 8 you get what to reorder, and I find nearby distributors.\n"
    "/cancel stops the current question."
)
HELP_HI = (
    "<b>StockSense</b> आपका स्टॉक संभालता है।\n"
    "• अपनी स्टॉक लिस्ट या बिक्री (PDF, Excel, CSV या फ़ोटो) भेजें।\n"
    "• बोलकर या लिखकर बताएं क्या बिका या आया: <i>PCM 12, ORS 8 बिका</i>।\n"
    "• पूछें: <i>ORS का कितना स्टॉक है?</i>\n"
    "• रोज़ सुबह 8 बजे बताऊंगा क्या मंगाना है, और पास के डिस्ट्रीब्यूटर ढूंढूंगा।\n"
    "/cancel से मौजूदा सवाल रद्द करें।"
)

ALL_KINDS = {"command", "text", "voice", "audio", "document", "photo", "contact", "location"}


def help_reply(ctx: Ctx) -> list[Reply]:
    return [Reply(ctx.t(HELP_EN, HELP_HI))]


@handler(name="help.command", kinds={"command"}, priority=10)
def help_command(ctx: Ctx) -> list[Reply] | None:
    return help_reply(ctx) if ctx.inbound.command == "/help" else None


@handler(name="help.fallback", kinds=ALL_KINDS, priority=999)
def help_fallback(ctx: Ctx) -> list[Reply]:
    return help_reply(ctx)
