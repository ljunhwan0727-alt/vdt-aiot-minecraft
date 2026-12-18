# -*- coding: utf-8 -*-
"""
Mobius MQTT 알림 -> VDT 상태 기반 Minecraft 디지털 트윈 제어
- 라즈베리파이(vdt_face_monitor.py)가 Mobius의 vdt_status 컨테이너에 올린 JSON 데이터를 수신
- 5가지 VDT 상태(NORMAL, TOO_CLOSE, TILTED, EYE_FATIGUE, AWAY)를 마인크래프트 블록과 채팅으로 시각화
"""

import json
import requests
import paho.mqtt.client as mqtt
from mcpi.minecraft import Minecraft
from mcpi.connection import RequestError

# ========= 1. Mobius / MQTT 설정 (노트북 환경에 맞게 확인) =========
# Mobius 서버와 이 코드를 같은 노트북에서 실행하면 127.0.0.1 그대로 사용
# 다른 PC에 Mobius가 있다면 해당 PC의 IP(예: 172.30.1.4)로 변경
MOBIUS_HOST = "127.0.0.1"
HTTP_PORT   = 7579
CSE_BASE    = "Mobius"
CSE_ID      = "Mobius2"

MQTT_HOST   = "127.0.0.1"
MQTT_PORT   = 1883

# conf.js의 설정과 동일하게 맞춤
AE_NAME     = "AIot-Demo"
AE_ID       = f"S{AE_NAME}"
CLIENT_ID   = "vdt_minecraft_twin"

CNT_NAME    = "vdt_status"
SUB_RN      = "sub_vdt"

# ========= 2. Minecraft 연결 =========
mc = Minecraft.create()  # 동일 PC면 기본값 (localhost, 4711)

# ========= 3. 블록 ID 및 디지털 트윈 상태 변수 =========
BLOCK_AIR      = 0
BLOCK_GLASS    = 20
BLOCK_WOOL     = 35   # data: 1=주황, 4=노랑, 11=파랑, 14=빨강
BLOCK_ICE      = 79
BLOCK_GLOW     = 89
BLOCK_EMERALD  = 133

MAX_TOWER_HEIGHT = 100

# 기준 좌표 (첫 메시지 수신 시 플레이어 앞쪽에 고정)
anchor_pos = None
tower_height = 0
last_status = None


def _get_player_pos():
    """플레이어 현재 좌표 조회 (기본 바인딩 -> 실패 시 첫 접속자)."""
    try:
        return mc.player.getTilePos()
    except Exception:
        pass
    ids_csv = mc.conn.sendReceive(b"world.getPlayerIds")
    ids = [int(x) for x in ids_csv.split(b",") if x]
    if not ids:
        raise RequestError(b"no players online")
    return mc.entity.getTilePos(ids[0])


def _ensure_anchor():
    """디지털 트윈 구조물을 세울 고정 기준 좌표를 최초 1회 설정."""
    global anchor_pos
    if anchor_pos is None:
        p = _get_player_pos()
        # 플레이어 기준 z+4 위치에 고정 공간 확보
        anchor_pos = (p.x, p.y, p.z + 4)
        print(f"[MC] Anchor initialized at {anchor_pos}")
        mc.postToChat(f"[VDT] Digital Twin Zone Ready at ({p.x}, {p.y}, {p.z + 4})")
    return anchor_pos


def clear_warning_zone(bx, by, bz):
    """건강 타워(bx-3, bz)를 제외한 경고 구조물 영역 초기화."""
    mc.setBlocks(bx - 2, by, bz - 2, bx + 3, by + 5, bz + 2, BLOCK_AIR)


def update_health_tower(bx, by, bz, height):
    """바른 자세(NORMAL) 보상용 건강 타워 생성/성장 (기준점 왼쪽 bx-4 위치)."""
    tx, tz = bx - 4, bz
    # 기존 타워 영역 정리 후 현재 높이만큼 쌓기
    mc.setBlocks(tx, by, tz, tx, by + MAX_TOWER_HEIGHT + 1, tz, BLOCK_AIR)
    if height > 0:
        mc.setBlocks(tx, by, tz, tx, by + height - 1, tz, BLOCK_EMERALD)
        mc.setBlock(tx, by + height, tz, BLOCK_GLOW)


def apply_vdt_to_minecraft(status: str, duration: int, abnormal_count: int):
    """수신한 VDT 상태에 따라 마인크래프트 월드와 채팅을 업데이트."""
    global tower_height, last_status

    try:
        bx, by, bz = _ensure_anchor()
        status_changed = (status != last_status)

        if status == "NORMAL":
            clear_warning_zone(bx, by, bz)
            if tower_height < MAX_TOWER_HEIGHT:
                tower_height += 1
            update_health_tower(bx, by, bz, tower_height)
            if status_changed or (duration % 4 == 0):
                mc.postToChat(
                    f"[VDT] NORMAL | Tower: {tower_height}/{MAX_TOWER_HEIGHT} (Dur: {duration}s)"
                )

        elif status == "TOO_CLOSE":
            clear_warning_zone(bx, by, bz)
            # 시야 앞쪽 3x3 유리 장벽 + 상단 빨간 경고 테두리
            mc.setBlocks(bx - 1, by, bz - 1, bx + 1, by + 2, bz - 1, BLOCK_GLASS)
            mc.setBlocks(bx - 1, by + 3, bz - 1, bx + 1, by + 3, bz - 1, BLOCK_WOOL, 14)
            if status_changed:
                mc.postToChat(
                    f"[VDT WARNING] TOO_CLOSE! Move back! (Abnormal: {abnormal_count})"
                )

        elif status == "TILTED":
            clear_warning_zone(bx, by, bz)
            # 기울어진 자세를 직관적으로 표현하는 대각선 노랑/주황 경고 블록
            mc.setBlock(bx - 1, by,     bz, BLOCK_WOOL, 4)
            mc.setBlock(bx,     by + 1, bz, BLOCK_WOOL, 1)
            mc.setBlock(bx + 1, by + 2, bz, BLOCK_WOOL, 4)
            mc.setBlock(bx + 2, by + 3, bz, BLOCK_WOOL, 1)
            if status_changed:
                mc.postToChat(
                    f"[VDT WARNING] TILTED! Straighten your head! (Abnormal: {abnormal_count})"
                )

        elif status == "EYE_FATIGUE":
            clear_warning_zone(bx, by, bz)
            # 눈 휴식 유도를 위한 파란/얼음 휴식 아치 구조물
            mc.setBlocks(bx - 1, by, bz, bx - 1, by + 2, bz, BLOCK_ICE)
            mc.setBlocks(bx + 1, by, bz, bx + 1, by + 2, bz, BLOCK_ICE)
            mc.setBlocks(bx - 1, by + 3, bz, bx + 1, by + 3, bz, BLOCK_WOOL, 11)
            if status_changed:
                mc.postToChat(
                    f"[VDT WARNING] EYE_FATIGUE! Rest your eyes! (Abnormal: {abnormal_count})"
                )

        elif status == "AWAY":
            clear_warning_zone(bx, by, bz)
            if status_changed:
                mc.postToChat("[VDT] AWAY | User left seat - Monitoring paused.")

        else:
            print(f"[MC] Unknown status ignored: {status}")
            return

        last_status = status
        print(f"[MC] Applied status={status}, dur={duration}s, abnormal={abnormal_count}, tower={tower_height}")

    except Exception as e:
        print(f"[MC-ERROR] {e}")


# ========= 4. Mobius 구독(SUB) 생성 =========
def ensure_subscription():
    url = f"http://{MOBIUS_HOST}:{HTTP_PORT}/{CSE_BASE}/{AE_NAME}/{CNT_NAME}"
    headers = {
        "Accept": "application/json",
        "X-M2M-RI": "ri-sub-vdt",
        "X-M2M-Origin": AE_ID,
        "Content-Type": "application/vnd.onem2m-res+json; ty=23",
    }
    payload = {
        "m2m:sub": {
            "rn": SUB_RN,
            "enc": {"net": [3]},  # CIN 생성(create) 시 알림
            "nu": [f"mqtt://{MQTT_HOST}/{AE_ID}?ct=json"],
            "exc": 0,
        }
    }
    try:
        res = requests.post(url, headers=headers, json=payload, timeout=5)
        if res.status_code == 201:
            print(f"[SUB] created: {SUB_RN}")
        elif res.status_code == 409:
            print(f"[SUB] already exists ({SUB_RN}) -> OK")
        else:
            print(f"[SUB-ERROR] {res.status_code} {res.text}")
    except requests.RequestException as e:
        print(f"[SUB-ERROR] Mobius 연결 실패: {e}")


# ========= 5. MQTT 수신 콜백 =========
def on_message(client, userdata, msg):
    try:
        payload = json.loads(msg.payload.decode("utf-8"))
        sgn = payload.get("pc", {}).get("m2m:sgn", {})

        # Mobius 구독 검증 요청(vrq)은 무시
        if sgn.get("vrq"):
            return

        cin = sgn["nev"]["rep"]["m2m:cin"]
        raw_con = cin.get("con", "")

        # JSON 문자열, dict, 단순 문자열 모두 안전하게 파싱
        if isinstance(raw_con, dict):
            vdt_data = raw_con
        elif isinstance(raw_con, str):
            try:
                parsed = json.loads(raw_con)
                vdt_data = parsed if isinstance(parsed, dict) else {"status": str(parsed).strip()}
            except json.JSONDecodeError:
                vdt_data = {"status": raw_con.strip()}
        else:
            vdt_data = {"status": str(raw_con).strip()}

        status = str(vdt_data.get("status", "")).strip().upper()
        duration = int(vdt_data.get("duration", 0))
        abnormal_count = int(vdt_data.get("abnormal_count", 0))

        print(f"[NOTI] VDT = {status} (duration={duration}s, abnormal={abnormal_count})")
        if status:
            apply_vdt_to_minecraft(status, duration, abnormal_count)

    except Exception as e:
        print(f"[PARSE-ERROR] {e}")


# ========= 6. 메인 실행 =========
if __name__ == "__main__":
    ensure_subscription()

    # paho-mqtt 1.x / 2.x 버전 모두 호환되도록 클라이언트 생성
    if hasattr(mqtt, "CallbackAPIVersion"):
        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION1,
            client_id=CLIENT_ID,
            clean_session=True,
        )
    else:
        client = mqtt.Client(client_id=CLIENT_ID, clean_session=True)

    client.on_message = on_message
    client.connect(MQTT_HOST, MQTT_PORT, 60)

    topic = f"/oneM2M/req/{CSE_ID}/{AE_ID}/json"
    client.subscribe(topic, qos=0)
    print(f"[MQTT] Subscribed : {topic}")
    print("[INFO] Waiting for VDT data from Mobius...")

    client.loop_forever()
