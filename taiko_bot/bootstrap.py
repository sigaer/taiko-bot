"""Installed standalone Bot entry; source checkouts are never searched at runtime."""
import os
from pathlib import Path


def create_app():
    import nonebot
    from .runtime.qq_adapter import Adapter as QQAdapter
    from onebot_runtime.adapter import Adapter as OneBotAdapter

    profile = os.environ.get("TAIKO_SONG_PROFILE", "client")
    if profile not in {"center", "client"}:
        raise ValueError("TAIKO_SONG_PROFILE must be center or client")
    if "TAIKO_DA2_MODE" in os.environ:
        from da2.ops.production import settings
        if profile != "center" or settings()[0] != "bot":
            raise RuntimeError("wrong DA2 service")
        if os.environ.get("HOST") != "127.0.0.1":
            raise RuntimeError("DA2 acceptance must be loopback only")
        os.environ["TAIKO_BOT_ENV_FILE"] = os.devnull
    runtime = Path(os.environ.get("TAIKO_RUNTIME_ROOT", os.environ.get("TAIKO_BOT_ROOT", "."))).resolve()
    os.environ.setdefault("TAIKO_BOT_ROOT", str(runtime))
    os.environ.setdefault("TAIKO_CENTER_ROOT", str(runtime))
    os.environ.setdefault("TAIKO_OFFLINE_ROOT", str(runtime))
    os.environ.setdefault("DRIVER", "~fastapi+~httpx+~websockets")
    if profile == "center":
        from taiko_bot.runtime.player.center.runtime_env import load_runtime_environment
        load_runtime_environment()
    from .runtime.message_channels import configure, observe
    enabled, channels = configure()
    nonebot.init(
        **channels,
        _env_file=os.environ.get("TAIKO_BOT_ENV_FILE", str(runtime / ".env.prod" if profile == "center" else runtime / ".env")),
        taiko_song_profile=profile,
        taiko_song_public_root=str(runtime),
    )
    driver = nonebot.get_driver()
    if enabled:
        driver.register_adapter(OneBotAdapter)
        driver.register_adapter(QQAdapter)
        if "TAIKO_DA2_MODE" in os.environ:
            observe(driver)
            if os.getenv("TAIKO_DA2_MODE") == "production" and os.getenv("TAIKO_MESSAGE_MODE") == "live":
                from .runtime.community.center.roster import install as install_roster
                install_roster(driver)
            if os.getenv("TAIKO_BOT_PROXY") == "1":
                from da2.bot_proxy import install
                install(driver)
    plugins = [
        "feature_handler", "taiko_bot.runtime.public",
        "taiko_bot.runtime.player.entry", "taiko_bot.runtime.community.community_entry",
        "taiko_bot.runtime.center_startup" if profile == "center" else "taiko_runtime_init",
        "bot_pool_metrics",
    ]
    if profile == "center":
        plugins.append("nonebot_plugin_groupmate_taiko")
    for name in plugins:
        if nonebot.load_plugin(name) is None:
            raise RuntimeError(f"Required Taiko module failed to load: {name}")
    if profile == "center" and "TAIKO_DA2_RUN_ID" in os.environ:
        from da2.groupmate_render import install as install_groupmate_render
        install_groupmate_render()
    # Registration publishes manifests and renews delivery leases. Keep it out of read-only checks.
    if profile == "center" and enabled:
        if 'TAIKO_DA2_RUN_ID' in os.environ:
            from da2.control_routing import install as install_command_routing
        else:
            from sakura_command_routing import install as install_command_routing
        install_command_routing("taiko")
    from .runtime.package_inventory import runtime_inventory
    nonebot.logger.info("Taiko runtime inventory: {}", runtime_inventory())
    app = nonebot.get_asgi()
    if profile == "client":
        from taiko_bot.local_api import app as local_app
        app.mount("/local-api", local_app)
    return app


def main():
    import nonebot
    create_app()
    nonebot.run()
