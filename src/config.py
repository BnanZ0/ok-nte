# ruff: noqa: E501

import os

from ok import Box, ConfigOption

from src import GAME_EXE
from src.audio.routing import create_background_audio_routing_config_option
from src.interaction.NTEInteraction import NTEInteraction
from src.process_feature import process_feature
from src.tasks import launcher_network
from src.ui.icons import feature_icon

if "PATH" not in os.environ:
    os.environ["PATH"] = ""

version = "dev"
# 不需要修改version, Github Action打包会自动修改

key_config_option = ConfigOption(
    "Game Hotkey Config",
    {  # 全局配置示例
        "Skill Key": "e",
        "Ultimate Key": "q",
        "Arc Key": "r",
        "Use QWERTY Physical Keys": False,
    },
    description="In Game Hotkey for Skills",
    config_description={
        "Use QWERTY Physical Keys": (
            "All letter/number keys, including every hotkey above, are replaced by US QWERTY\n"
            "physical positions, not your current layout's printed keys."
        ),
    },
)

monthly_card_config_option = ConfigOption(
    "Monthly Card Config",
    {"Check Monthly Card": True, "Monthly Card Time": 5},
    description="Turn on to avoid interruption by monthly card when executing tasks",
    config_description={
        "Check Monthly Card": "Check for monthly card to avoid interruption of tasks",
        "Monthly Card Time": "Your computer's local time when the monthly card will popup, hour in (1-24)",
    },
)

sound_trigger_config_option = ConfigOption(
    "Sound Trigger Config",
    {
        "Enable Sound Trigger": True,
        "Dodge All Attacks": True,
        "Dodge Threshold": 0.13,
        "Counter Attack Threshold": 0.12,
    },
    description="Sound-based dodge and counter trigger settings",
    config_description={
        "Enable Sound Trigger": "Enable sound recognition for automatic dodge and counter attacks",
        "Dodge All Attacks": "Dodge all attacks without performing counter attacks",
        "Dodge Threshold": "Dodge sound recognition threshold (0.0-1.0, lower is more sensitive)",
        "Counter Attack Threshold": "Counter attack sound recognition threshold (0.0-1.0, lower is more sensitive)",
    },
)

cursor_sync_config_option = ConfigOption(
    "防止 NTE 移动鼠标",
    {"启用": True},
    description=("后台运行时，在 NTE 将鼠标移动到屏幕中心后，自动恢复鼠标位置。"),
)
launcher_network_option = ConfigOption(
    launcher_network.CONFIG_NAME,
    {launcher_network.DIRECT: False, launcher_network.RETRY: False},
    description="仅适用于 Windows 国服启动器。",
    config_description={
        launcher_network.DIRECT: (
            "新启动的国服启动器及继承其环境的子进程将尝试直连所有地址。"
            "需要代理的网络请勿开启。系统设置和已运行的启动器不受影响。"
        ),
        launcher_network.RETRY: "识别到国服网络错误 -314 时最多重试两次, 可能延长启动等待时间。",
    },
)
background_audio_routing_config_option = create_background_audio_routing_config_option()


def blur_area(width, height):
    return Box(width * 0, height * 0.9769, to_x=width * 0.0943, to_y=height * 1)


config = {
    "custom_tasks": True,  # enable creating and editing custom tasks
    "plugin": True,
    "plugin_repositories": [  # 未安装的 GitHub 插件会显示在插件页
        # 只填 URL 字符串时, 使用仓库名称并显示于所有界面语言。
        {
            "url": "https://github.com/Camellune/ok-nte-cultivation-goal",
            "name": "消耗体力培养角色",  # 可选, 默认显示仓库名称
            "file_name": "cultivation_goal",  # 可选, 对应插件清单, 用于识别本地安装
            "supported_languages": ["zh_CN"],  # 可选, 省略或留空时不限语言
        },
        {
            "url": "https://github.com/Camellune/ok-nte-city-delivery",
            "name": "运通全城",
            "file_name": "city_delivery",
            "supported_languages": ["zh_CN"],
        },
        {
            "url": "https://github.com/Lucien0/ok-nte-drive-fit",
            "name": "空幕 · 驱动块优先配装",
            "file_name": "nte_drive_fit",
            "supported_languages": ["zh_CN"],
        },
    ],
    "gui": {
        "type": "qt",
    },
    "task_category_icons": {
        "all": feature_icon("all-task"),
        "onetime": feature_icon("onetime-task"),
        "trigger": feature_icon("trigger-task"),
    },
    "task_category_colors": {
        "all": {"light": "#526174", "dark": "#B5BECF"},
        "onetime": {"light": "#087C70", "dark": "#72D9CC"},
        "trigger": {"light": "#AC3652", "dark": "#F09AA8"},
        "group:体力本": {"light": "#2668AA", "dark": "#8ABCF0"},
        "group:都市闲趣": {"light": "#8C651A", "dark": "#E8C27C"},
        "group:活动": {"light": "#7846B5", "dark": "#CBA6F7"},
    },
    "debug": False,  # Optional, default: False
    "use_gui": True,  # 目前只支持True
    "config_folder": "configs",  # 最好不要修改
    "global_configs": [
        key_config_option,
        monthly_card_config_option,
        sound_trigger_config_option,
        cursor_sync_config_option,
        launcher_network_option,
        background_audio_routing_config_option,
    ],
    # "screenshot_processor": make_bottom_left_black,  # 在截图的时候对frame进行修改, 可选
    "blur_area": blur_area,
    "gui_icon": "icons/icon.png",  # 窗口图标, 最好不需要修改文件名
    "wait_until_before_delay": 0,
    "wait_until_check_delay": 0,
    "wait_until_settle_time": 0,  # 调用 wait_until时候, 在第一次满足条件的时候, 会等待再次检测, 以避免某些滑动动画没到预定位置就在动画路径中被检测到
    "ocr": {  # 可选, 使用的OCR库
        "default": {
            "lib": "onnxocr",
            "auto_simplify": True,
            "params": {
                "use_openvino": True,
                "use_npu": False,
            },
        },
    },
    "windows": {  # Windows游戏请填写此设置
        "exe": GAME_EXE,
        "hwnd_class": "UnrealWindow",
        "interaction": [NTEInteraction],
        # Genshin:某些操作可以后台, 部分游戏支持 PostMessage:可后台点击, 极少游戏支持 ForegroundPostMessage:前台使用PostMessage Pynput/PyDirect:仅支持前台使用
        "capture_method": [
            "WGC",
            "BitBlt_RenderFull",
        ],  # Windows版本支持的话, 优先使用WGC, 否则使用BitBlt_Full. 支持的capture有 BitBlt, WGC, BitBlt_RenderFull, DXGI
        "check_hdr": False,  # 当用户开启AutoHDR时候提示用户, 但不禁止使用
        "force_no_hdr": False,  # True=当用户开启AutoHDR时候禁止使用
        "require_bg": True,  # 要求使用后台截图
        "start_exe": False,
    },
    "browser": {
        "url": "https://yh.wanmei.com/cloud/",
        "resolution": (1920, 1080),
        "channels": ["msedge", "chrome", "chromium"],
        "navigation_timeout": 120,
        # Keep SDR video in the compositor; direct video overlays clip WGC colors on HDR displays.
        "args": [
            "--webrtc-ip-handling-policy=default",
            "--force-color-profile=srgb",
            "--disable-direct-composition",
        ],
        "nick": "云游戏(未经充分测试, 需要Win11并安装Chrome或Edge)",
    },
    # 'adb': {  # Windows游戏请填写此设置, mumu模拟器使用原生截图和input,速度极快. 其他模拟器和真机使用adb,截图速度较慢
    #     'packages': ['com.abc.efg1', 'com.abc.efg1']
    # },
    "start_timeout": 120,  # default 60
    "window_size": {  # ok-script窗口大小
        "width": 1200,
        "height": 800,
        "min_width": 960,
        "min_height": 640,
    },
    "supported_resolution": {
        "ratio": "16:9",  # 支持的游戏分辨率
        "min_size": (1920, 1080),  # 支持的最低游戏分辨率
        "resize_to": [
            (3840, 2160),
            (2560, 1440),
            (1920, 1080),
        ],  # 可选, 如果非16:9自动缩放为 resize_to
    },
    "links": {  # 关于里显示的链接, 可选
        "default": {
            "github": "https://github.com/BnanZ0/ok-nte",
            "discord": "https://discord.gg/vVyCatEBgA",
            "download": "https://ok-script.com/ok-nte",
            "sponsor": "https://github.com/BnanZ0/ok-nte/blob/main/SPONSOR.md",
            "share": "Download OK-NTE https://ok-script.com/ok-nte",
            "faq": "https://ok-script.com/ok-nte",
        },
        "zh_CN": {
            "github": "https://github.com/BnanZ0/ok-nte",
            "discord": "https://discord.gg/vVyCatEBgA",
            "download": "https://ok-script.com/ok-nte",
            "sponsor": "https://cnb.cool/BnanZ0/ok-nte-update/-/blob/main/SPONSOR.md",
            "share": "下载 OK-NTE https://ok-script.com/ok-nte",
            "faq": "https://ok-script.com/ok-nte",
            "qq_group": "https://qm.qq.com/q/ZJaIaEb5iE",
            "qq_channel": "https://pd.qq.com/s/djmm6l44y",
        },
    },
    "about": """
        <p style="color:red;">
        <strong>本软件是免费开源的。</strong> 如果你被收费，请立即退款。请访问 QQ 频道或 GitHub 下载最新的官方版本。<br>
        <strong>This software is free and open-source.</strong> If you were charged for it, please request a refund immediately. Visit the QQ channel or GitHub to download the latest official version.
        </p>

        <p style="color:red;">
            <strong>本软件仅供个人使用，用于学习 Python 编程、计算机视觉、UI 自动化等。</strong> 请勿将其用于任何营利性或商业用途。<br>
            <strong>This software is for personal use only, intended for learning Python programming, computer vision, UI automation, and similar purposes.</strong> Do not use it for any commercial or profit-seeking activities.
        </p>

        <p style="color:red;">
            <strong>使用本软件可能会导致账号被封。</strong> 请在了解风险后再使用。<br>
            <strong>Using this software may result in account bans.</strong> Please proceed only if you fully understand the risks.
        </p>
    """,
    "screenshots_folder": "screenshots",  # 截图存放目录, 每次重新启动会清空目录
    "gui_title": "ok-nte",  # 窗口名
    "template_matching": {  # 可选, 如使用OpenCV的模板匹配
        "template_folder": os.path.join("assets", "templates"),
        "default_horizontal_variance": 0.002,  # 默认x偏移, 未传入box时按模板坐标确定搜索范围
        "default_vertical_variance": 0.002,  # 默认y偏移
        "default_threshold": 0.7,  # 默认threshold
        "feature_processor": process_feature,
    },
    "template_tab": {
        # 默认是否生成标签枚举
        "generate_label_enum": True,
        # 默认标签枚举的相对路径
        "label_enum_relative_path": "src/Labels",
    },
    "version": version,  # 版本
    "my_app": [
        "src.globals",
        "Globals",
    ],  # 可选. 全局单例对象, 可以存放加载的模型, 使用og.my_app调用
    "onetime_tasks": [  # 用户点击触发的任务
        ["src.tasks.onetime.LauncherTask", "LauncherTask"],
        ["src.tasks.daily.DailyRoutineTask", "DailyRoutineTask"],
        ["src.tasks.onetime.FishingTask", "FishingTask"],
        ["src.tasks.onetime.AnomalyTask", "AnomalyTask"],
        ["src.tasks.onetime.AnomalyHunter", "AnomalyHunter"],
        ["src.tasks.onetime.AnomalyPilgrimage", "AnomalyPilgrimage"],
        ["src.tasks.onetime.RhythmTask", "RhythmTask"],
        ["src.tasks.onetime.OwnerSelectionTask", "OwnerSelectionTask"],
        ["src.tasks.onetime.AutoHeistTask", "AutoHeistTask"],
        ["src.tasks.onetime.BagelAITools", "BagelAITools"],
        ["src.tasks.onetime.WhirlwindTask", "WhirlwindTask"],
        ["src.tasks.onetime.DSDFarmTask", "DSDFarmTask"],
        ["src.tasks.onetime.VolleyballTask", "VolleyballTask"],
        ["src.tasks.onetime.DartTask", "DartTask"],
        ["src.tasks.onetime.AutoRewindCoinTask", "AutoRewindCoinTask"],
        ["src.tasks.onetime.AutoShopExchangeTask", "AutoShopExchangeTask"],
        ["src.tasks.onetime.FishFrenzyTask", "FishFrenzyTask"],
        # 测试相关
        ["src.tasks.debug.CombatDetectionTestTask", "CombatDetectionTestTask"],
        ["src.tasks.debug.DebugCharTask", "DebugCharTask"],
        # ["ok", "DiagnosisTask"],
        # 日常相关
        ["src.tasks.daily.DailyClaimTask", "DailyClaimTask"],
        ["src.tasks.daily.GiftTask", "GiftTask"],
        ["src.tasks.daily.CoffeeTask", "CoffeeTask"],
        ["src.tasks.daily.FountainTask", "FountainTask"],
        ["src.tasks.daily.FurnitureTask", "FurnitureTask"],
        ["src.tasks.daily.CinemaDateTask", "CinemaDateTask"],
        ["src.tasks.daily.DailyNightsTask", "DailyNightsTask"],
        ["src.tasks.daily.StoreTask", "StoreTask"],
    ],
    "trigger_tasks": [  # 不断执行的触发式任务
        ["src.tasks.trigger.AutoCombatTask", "AutoCombatTask"],
        ["src.tasks.trigger.SoundTriggerTask", "SoundTriggerTask"],
        ["src.tasks.trigger.SkipDialogTask", "SkipDialogTask"],
        ["src.tasks.trigger.FastTravelTask", "FastTravelTask"],
        ["src.tasks.trigger.HeistTask", "HeistTask"],
        ["src.tasks.trigger.AutoLoginTask", "AutoLoginTask"],
    ],
    "custom_tabs": [
        ["src.ui.DailyRoutineTab", "DailyRoutineTab"],
        ["src.ui.GiftManagerTab", "GiftManagerTab"],
        ["src.ui.CharHubTab", "CharHubTab"],
        ["src.ui.MidiPlayerTab", "MidiPlayerTab"],
        # ['src.ui.MyTab', 'MyTab'], #可选, 自定义UI, 显示在侧边栏
    ],
    "scene": ["src.scene.NTEScene", "NTEScene"],
    "update_pyappify": {
        "to_version": "2.0.1",
        "zip_url": "https://github.com/BnanZ0/ok-nte/releases/download/v1.6.9/ok-nte-win32.zip",
        "sha256": "3ae34e7904a57ec2362d862929e01c88e2105909d53ee6d348626a66c4c06fd9"
    },
}
