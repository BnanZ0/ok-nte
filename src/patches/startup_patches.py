from ok.core.ui_config import resolve_ui_config
from ok.util.process import parse_arguments_to_map

from src.patches.bot_notification_patch import install_bot_notification_patch
from src.patches.i18n_patch import install_i18n_patch
from src.patches.package_update_patch import install_package_update_patch
from src.patches.plugin_repository_patch import install_plugin_repository_patch
from src.patches.task_group_filter_patch import install_task_group_filter_patch
from src.patches.theme_patch import install_theme_patch


def install_startup_patches():
    from src.config import config
    install_package_update_patch()
    install_i18n_patch()
    if config.get("debug"):
        run_code_tab = ["src.ui.RunCodeTab", "RunCodeTab"]
        custom_tabs = config.setdefault("custom_tabs", [])
        if run_code_tab not in custom_tabs:
            custom_tabs.append(run_code_tab)

    use_gui = resolve_ui_config(config) is not None and not parse_arguments_to_map()["headless"]
    install_bot_notification_patch(use_gui=use_gui)
    if use_gui:
        install_task_group_filter_patch()
        install_theme_patch()
        if config.get("plugin"):
            install_plugin_repository_patch(config.get("plugin_repositories", ()))
