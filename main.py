if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()

    import os
    import sys

    if getattr(sys, "frozen", False):
        os.chdir(os.path.dirname(os.path.abspath(sys.executable)))

    from src.runtime.user_data_migration import migrate_user_data

    migrate_user_data()

    from src.config import config
    from src.patches.startup_patches import install_startup_patches
    from src.patches.wgc_compat import install_wgc_compat

    install_startup_patches(config)
    # 必须在 OK(config) 构造之前：框架在 __init__ 里就会按 capture_method 筛选后端。
    install_wgc_compat()

    import ok

    ok_instance = ok.OK(config)
    ok_instance.start()
