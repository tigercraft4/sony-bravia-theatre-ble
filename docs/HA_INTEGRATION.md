# Integração no Home Assistant — recomendação

## Recomendação: opção (a) — custom integration Python sobre BLE, via proxy ESPHome

Justificação (origem entre parêntesis):
- O controlo da BRAVIA Connect é **BLE GATT**, não RFCOMM/SPP. A app não tem nenhum `BluetoothSocket`/RFCOMM; o protocolo Tandem é transportado no serviço GATT `5b833e25` (APK, ver PROTOCOL.md §1–2).
- A barra anuncia por BLE com Company ID Sony `0x012D` e serviço `0xFD82`, com a flag "Tandem SSH over BLE" ligada (scan passivo a partir do Mac, decodificado com `Z6/C2882f.java`).
- Os proxies ESPHome (`bluetooth_proxy: active: true`) fazem ligações GATT ativas. O HA encaminha o `BleakClient` de forma transparente através de `habluetooth`, por isso o mesmo `sony_bt.py` funciona no Mac, no adaptador local do HA ou num proxy.
- (b) ESP32 com firmware próprio não é necessário (só seria preciso para BT Classic). (c) Um daemon MQTT funciona, mas acrescenta uma peça que não traz vantagem quando há proxies.

## Arquitetura

```
 BRAVIA Theatre System 6  ◄── BLE GATT (5b833e25: write c66 / notify c67) ──►  ESP32 bluetooth_proxy
                                                                                      │ API nativa ESPHome
                                                                                      ▼
                                                    Home Assistant: habluetooth → bleak-retry-connector
                                                       custom_components/sony_bravia_theatre
                                                         ├─ sony_bt.py      (framing, seq/ACK, SSH)
                                                         ├─ __init__.py     (ligação persistente + estado)
                                                         ├─ config_flow.py  (descoberta BLE: mfr 0x012D + svc FD82)
                                                         └─ media_player.py (power/volume/mute/input/sound mode)
```

Mais tarde, entidades extra: `number` (subwoofer, traseiras, graves), `switch` (night mode, voice mode), `select` (sound field), todas sobre as chaves de PROTOCOL.md §5.2 depois de confirmadas.

## ESPHome — proxy perto da barra

Usar um ESP32 "clássico" ou S3/C3. Para BLE, todos servem; o requisito de ESP32 clássico só existia para BT Classic.

```yaml
esphome:
  name: bt-proxy-sala
esp32:
  board: esp32dev
  framework:
    type: esp-idf
wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password
api:
  encryption:
    key: !secret api_key
ota:
  - platform: esphome
logger:
esp32_ble_tracker:
  scan_parameters:
    active: true
bluetooth_proxy:
  active: true
```

## Instalar o esqueleto
1. Copiar `custom_components/sony_bravia_theatre/` para `/config/custom_components/`. **Substituir o symlink `sony_bt.py` por uma cópia do ficheiro.**
2. Reiniciar o HA. A barra deve aparecer em *Definições → Dispositivos → Descobertos*.
3. Power, volume, mute e entrada já estão ligados às chaves confirmadas (`const.py`). Falta resolver o bonding (ver abaixo).

## Limitações e riscos

| Tema | Estado |
|---|---|
| Conflito com a app do telemóvel | **Por confirmar.** Existem chaves `client_control.mutex.am_i/any` (DART:strings), o que sugere vários clientes com um mutex. Testar com a app aberta e fechada. |
| Bonding / endereço | **Confirmado: bonding obrigatório** (`Insufficient Encryption` na c91) e endereço aleatório rotativo (RPA). O HA precisa de um bond próprio com a barra para resolver o endereço (IRK) e encriptar a ligação. Emparelhar através de um proxy ESPHome é limitado; se não funcionar, usar o adaptador Bluetooth local do HA. **Este é o principal bloqueio em aberto.** |
| Slots do proxy | Um ESP32 aguenta ~3 ligações ativas em simultâneo; a barra fica com uma de forma permanente. |
| Alcance | RSSI −71 a −74 dBm no Mac. Pôr o proxy a menos de ~5 m da barra. |
| Standby | Por confirmar se a barra continua a anunciar e a aceitar GATT em standby (depende de `system_setting.bt_standby`/`nw_bt_standby`). Ver passo 9 da captura. |
| HDMI-CEC | Se a barra estiver em eARC com uma TV integrada no HA, power, volume e mute já podem vir pela TV (CEC). O BLE acrescenta modo de som, night, voice, sub e traseiras, e estado sem depender da TV. |
| Versões de firmware | O protocolo tem versão (`GET_PROTOCOL_VERSION_INFO`); guardar a resposta e avisar se mudar. |
