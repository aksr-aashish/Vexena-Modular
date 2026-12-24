import importlib
import logging
from telegram.ext import ApplicationHandlerStop

logger = logging.getLogger(__name__)

COMMAND_SPECS: dict[str, tuple[str, str]] = {
    "stats": ("basic", "stats_cmd"),
    "admins": ("basic", "admins_cmd"),
    "id": ("basic", "id_cmd"),
    "info": ("basic", "info_cmd"),
    "antispam": ("antispam", "antispam_cmd"),
    "allow": ("antispam", "allow_cmd"),
    "spamwords": ("antispam", "spamwords_cmd"),
    "rmspamword": ("antispam", "rmspamword_cmd"),
    "trust": ("trust", "trust_cmd"),
    "settrust": ("trust", "settrust_cmd"),
    "resettrust": ("trust", "resettrust_cmd"),
    "setglobaltrust": ("trust", "setglobaltrust_cmd"),
    "resetglobaltrust": ("trust", "resetglobaltrust_cmd"),
    "warn": ("warns", "warn_cmd"),
    "warns": ("warns", "warns_cmd"),
    "resetwarns": ("warns", "resetwarns_cmd"),
    "mute": ("bans", "mute_cmd"),
    "unmute": ("bans", "unmute_cmd"),
    "ban": ("bans", "ban_cmd"),
    "unban": ("bans", "unban_cmd"),
    "kick": ("bans", "kick_cmd"),
    "promote": ("admin_tools", "promote_cmd"),
    "demote": ("admin_tools", "demote_cmd"),
    "locks": ("locks", "locks_cmd"),
    "lock": ("locks", "lock_cmd"),
    "unlock": ("locks", "unlock_cmd"),
    "notes": ("notes", "notes_cmd"),
    "filters": ("notes", "filters_cmd"),
}

_COMMAND_MAP_CACHE: dict[str, object] | None = None


def get_command_map() -> dict[str, object]:
    global _COMMAND_MAP_CACHE
    if _COMMAND_MAP_CACHE is not None:
        return _COMMAND_MAP_CACHE

    resolved: dict[str, object] = {}
    for cmd, (mod_name, attr_name) in COMMAND_SPECS.items():
        try:
            mod = importlib.import_module(f"vexena.modules.{mod_name}")
            fn = getattr(mod, attr_name, None)
            if callable(fn):
                resolved[cmd] = fn
            else:
                logger.warning("owner_ai: missing %s.%s", mod_name, attr_name)
        except Exception as exc:
            logger.warning("owner_ai: skip %s (%s)", mod_name, exc)

    _COMMAND_MAP_CACHE = resolved
    return resolved


async def _run_real_command(update, context, cmd_name: str, args: list[str]) -> bool:
    handler = get_command_map().get(cmd_name)
    if not callable(handler):
        return False
    old_args = context.args
    context.args = args
    try:
        try:
            await handler(update, context)
        except ApplicationHandlerStop:
            pass
        return True
    finally:
        context.args = old_args
