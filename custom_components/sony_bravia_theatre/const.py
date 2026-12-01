DOMAIN = "sony_bravia_theatre"

# Chaves confirmadas por captura (PROTOCOL.md §7.3)
K_POWER, K_VOLUME, K_MUTE, K_INPUT = "Aa", "Va", "Vb", "Pa"
K_SOUND_FIELD, K_VOICE, K_NIGHT, K_SUB, K_REAR = "Sa", "Sd", "Se", "Vd", "Vf"
# Entradas (captura + confirmação do utilizador: TV → Bluetooth → Audio In → TV)
INPUTS = {0: "TV", 1: "Bluetooth", 2: "Audio In"}
VOLUME_MAX = 50  # por confirmar
