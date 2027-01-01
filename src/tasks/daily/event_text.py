"""Exact game strings from NTE_Assets/Localization/*/game.json, grouped by function.

The bundled PP-OCRv6 small dictionary covers these zh-Hans, zh-Hant, en, ja, es,
fr and de labels. It lacks Hangul and Cyrillic.
"""

import unicodedata


def normalize(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def _words(*texts):
    return frozenset(map(normalize, texts))


# ST_UI_J.MainActivity_01
LIMITED = _words(
    "限时",
    "限時",
    "Limited-Time",
    "期間限定",
    "Por tiempo limitado",
    "À durée limitée",
    "Zeitlich begrenzt",
)
# ST_Ui.Activity_OpSignIn_des
SIGN_IN = _words(
    "签到领取奖励",
    "簽到領取獎勵",
    "Sign in to Claim Rewards",
    "ログインボーナスを受け取る",
    "Inicia sesión para recibir recompensas",
    "Connectez-vous pour obtenir vos récompenses",
    "Melde dich an, um Belohnungen zu erhalten",
)
# ST_Common.ActSignUpAlreadyGet
AVAILABLE = _words(
    "可领取",
    "可領取",
    "Available",
    "受取可能",
    "Disponible",
    "Verfügbar",
)
# ST_Common.ActSignUpUnLock
CLAIMED = _words(
    "已领取",
    "已領取",
    "Claimed",
    "受取済み",
    "Recibido",
    "Réclamée",
    "Abgeholt",
)
# ST_UI_C.BPUI_OpActBondResonanceMainForm_6
TARGET = _words(
    "目标奖励",
    "目標獎勵",
    "Target Reward",
    "目標報酬",
    "Recompensa de objetivo",
    "Récompense de Cible",
    "Zielbelohnung",
)
# ST_UI_C.BPUI_OpActBondResonanceQuestMain_2
REWARDS = _words(
    "同行奖励",
    "同行獎勵",
    "Companion Reward",
    "同行報酬",
    "Recompensa de acompañante",
    "Récompense de Camarade",
    "Gefährte-Belohnung",
)
# ST_UI_C.BPUI_OpActBondResonanceQuestMain_3
QUESTS = _words(
    "同行任务",
    "同行任務",
    "Companion Quest",
    "同行クエスト",
    "Misión de acompañante",
    "Quête de Camarade",
    "Gefährte-Mission",
)
# ST_UI_C.BPUI_OpActBondResonanceQuestMain_4
DAILY = _words(
    "每日任务",
    "每日任務",
    "Daily Quest",
    "デイリークエスト",
    "Misión diaria",
    "Quête quotidienne",
    "Tagesmission",
)
# ST_UI_C.BPUI_OpActBondResonanceQuestMain_5
TIMED = _words(
    "限时任务",
    "限時任務",
    "Time-limited Quest",
    "期間限定クエスト",
    "Misión por tiempo limitado",
    "Quête à durée limitée",
    "Zeitlich begrenzte Quest",
)
# ST_UI_C.BPUI_OpActBondResonanceQuestSlot_1
COMPLETE = _words(
    "已完成",
    "Complete",
    "クリア",
    "Completado",
    "Terminé",
    "Abgeschlossen",
)
# ST_Ui.W_HTButton_Recieve
CLAIM = _words(
    "领取",
    "領取",
    "Claim",
    "受け取る",
    "Recibir",
    "Réclamer",
    "Abholen",
)
# ST_Common.ui_reward_get
CLAIM_REWARDS = _words(
    "领取奖励",
    "領取獎勵",
    "Claim Rewards",
    "報酬受取",
    "Reclamar recompensas",
    "Réclamer les récompenses",
    "Belohnungen abholen",
)
