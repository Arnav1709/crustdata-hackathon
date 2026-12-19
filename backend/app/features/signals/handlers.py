import html

from app.agent.registry import action
from app.agent.types import Ctx, Reply
from app.features.signals import alerts, signals
from app.models import Product


@action("alerts.snooze")
def snooze(ctx: Ctx, args: list[str]) -> list[Reply]:
    product = ctx.owned(Product, args[0] if args else "")
    product.alert_snoozed_until = alerts.snooze_until(ctx.shop, signals.local_today(ctx.shop))
    name = html.escape(product.name)
    return [
        Reply(
            ctx.t(
                f"OK, I'll remind you about <b>{name}</b> tomorrow.",
                f"ठीक है, <b>{name}</b> के बारे में कल याद दिलाऊंगा।",
            )
        )
    ]
