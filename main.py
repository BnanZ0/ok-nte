def main(*, debug: bool = False):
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

    if debug:
        config["debug"] = True
    install_startup_patches()

    import ok

    ok_instance = ok.OK(config)
    ok_instance.start()


if __name__ == "__main__":
    main()
