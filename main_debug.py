if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()

    from src.runtime.user_data_migration import migrate_user_data

    migrate_user_data()

    from src.config import config
    from src.patches.startup_patches import install_startup_patches

    config["debug"] = True
    install_startup_patches(config)

    import ok

    ok_instance = ok.OK(config)
    ok_instance.start()
