DOMAIN = "sony_bravia_theatre"
CONF_DEVICE_ID = "device_id"

# Chaves confirmadas por captura (PROTOCOL.md §7.3)
K_POWER, K_VOLUME, K_MUTE, K_INPUT = "Aa", "Va", "Vb", "Pa"
K_SOUND_FIELD, K_VOICE, K_NIGHT, K_SUB, K_REAR = "Sa", "Sd", "Se", "Vd", "Vf"
# Entradas (captura + confirmação do utilizador: TV → Bluetooth → Audio In → TV)
INPUTS = {0: "TV", 1: "Bluetooth", 2: "Audio In"}
# O máximo real ainda não foi confirmado. O cliente nunca envia mais de 30 (KEYS em
# sony_bt.py), por isso volume_level = 1.0 corresponde a 30.
VOLUME_MAX = 30
RECONNECT_BACKOFF = (5, 10, 30, 60, 120)
