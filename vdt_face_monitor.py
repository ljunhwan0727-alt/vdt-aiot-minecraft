import argparse
import json
import math
import os
import socket
import time

import cv2
import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision

# ==========================================
# 1. 기본 설정 및 임계치 (환경에 맞게 조절)
# ==========================================
HOST = '127.0.0.1'
PORT = 3105
CONTAINER_NAME = 'vdt_status'
DEFAULT_MODEL_PATH = 'face_landmarker.task'

# VDT 판별 임계치 (화면 좌측 상단 수치를 보고 본인 환경에 맞게 미세 조정)
TOO_CLOSE_RATIO_TH = 0.24   # 화면 너비 대비 양 눈 외측 거리 비율 (초과 시 TOO_CLOSE)
TILT_ANGLE_TH = 15.0        # 양 눈 수평 기울기 각도 (도, 이상 시 TILTED)
EAR_TH = 0.20               # 눈 종횡비(EAR) (미만 시 눈 감김/졸음)

# 상태 확정을 위한 최소 유지 시간 (초)
HOLD_TIME = {
    'EYE_FATIGUE': 2.0,     # 눈 감김 2초 이상
    'TOO_CLOSE': 3.0,       # 화면 근접 3초 이상
    'TILTED': 3.0,          # 고개 기울어짐 3초 이상
    'AWAY': 5.0,            # 얼굴 미검출 5초 이상
    'NORMAL': 0.5,          # 정상 자세 복귀 0.5초 이상 (깜빡임 방지)
}

SEND_INTERVAL = 2.0         # 같은 상태 유지 시 Mobius 주기적 전송 간격 (초)

# MediaPipe 478 랜드마크 중 눈 윤곽 인덱스
RIGHT_EYE_IDX = [33, 160, 158, 133, 153, 144]
LEFT_EYE_IDX = [362, 385, 387, 263, 373, 380]

# 상태별 화면 표시 색상 (BGR)
STATUS_COLORS = {
    'NORMAL': (0, 220, 0),
    'TOO_CLOSE': (0, 0, 255),
    'TILTED': (0, 165, 255),
    'EYE_FATIGUE': (255, 0, 255),
    'AWAY': (180, 180, 180),
}


# ==========================================
# 2. 실행 인자 및 소켓 연결
# ==========================================
parser = argparse.ArgumentParser(description='MediaPipe Face Landmarker VDT Monitor')
parser.add_argument('-m', '--model', default=DEFAULT_MODEL_PATH,
                    help='Path to face_landmarker.task model file')
parser.add_argument('-c', '--camera', type=int, default=0,
                    help='Camera index (default: 0)')
parser.add_argument('--no-server', action='store_true',
                    help='Run locally without connecting to nCube/Mobius')
args = parser.parse_args()

upload_client = None
if not args.no_server:
    try:
        upload_client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        upload_client.connect((HOST, PORT))
        print(f'[INFO] Connected to nCube TAS ({HOST}:{PORT})')
    except OSError as e:
        print(f'[WARN] nCube 연결 실패 ({e}) -> 로컬 테스트 모드로 실행합니다.')
        upload_client = None


def send_cin(con, msg):
    """nCube TAS(3105 포트)로 정제된 VDT 데이터를 전송"""
    cin = {'ctname': con, 'con': msg}
    payload = json.dumps(cin) + '<EOF>'

    if upload_client is None:
        print(f'[LOCAL] {con} <- {msg}')
        return

    try:
        upload_client.sendall(payload.encode('utf-8'))
        print(f'[SEND] {payload} -> {con}')
    except OSError as e:
        print(f'[ERROR] 데이터 전송 실패: {e}')


# ==========================================
# 3. 기하학적 VDT 지표 계산 함수
# ==========================================
def calc_ear(landmarks, indices, width, height):
    """6개 눈 윤곽 랜드마크로 눈 종횡비(EAR) 계산"""
    pts = [(landmarks[i].x * width, landmarks[i].y * height) for i in indices]
    v1 = math.hypot(pts[1][0] - pts[5][0], pts[1][1] - pts[5][1])
    v2 = math.hypot(pts[2][0] - pts[4][0], pts[2][1] - pts[4][1])
    horiz = math.hypot(pts[0][0] - pts[3][0], pts[0][1] - pts[3][1])
    if horiz < 1e-6:
        return 0.0
    return (v1 + v2) / (2.0 * horiz)


def analyze_vdt_metrics(landmarks, width, height):
    """양 눈 거리 비율, 고개 기울기(Roll), 평균 EAR 계산"""
    p33 = (landmarks[33].x * width, landmarks[33].y * height)
    p263 = (landmarks[263].x * width, landmarks[263].y * height)

    # 좌우 반전 여부와 무관하게 왼쪽/오른쪽 점 정렬
    left_pt, right_pt = (p33, p263) if p33[0] < p263[0] else (p263, p33)
    dx = right_pt[0] - left_pt[0]
    dy = right_pt[1] - left_pt[1]

    # 1) 화면 근접도 (화면 너비 대비 양 눈 외측 거리 비율)
    eye_dist_ratio = math.hypot(dx, dy) / float(width)

    # 2) 고개 기울기 (Roll 각도, 절댓값)
    tilt_angle = abs(math.degrees(math.atan2(dy, dx)))

    # 3) 양쪽 눈 평균 EAR
    right_ear = calc_ear(landmarks, RIGHT_EYE_IDX, width, height)
    left_ear = calc_ear(landmarks, LEFT_EYE_IDX, width, height)
    avg_ear = (right_ear + left_ear) / 2.0

    return eye_dist_ratio, tilt_angle, avg_ear, left_pt, right_pt


def classify_raw_state(eye_dist_ratio, tilt_angle, avg_ear):
    """단일 프레임 기준 원시 상태 분류 (우선순위: 눈 피로 > 근접 > 기울기 > 정상)"""
    if avg_ear < EAR_TH:
        return 'EYE_FATIGUE'
    if eye_dist_ratio > TOO_CLOSE_RATIO_TH:
        return 'TOO_CLOSE'
    if tilt_angle >= TILT_ANGLE_TH:
        return 'TILTED'
    return 'NORMAL'


# ==========================================
# 4. 보고서 캡처용 오버레이 그리기
# ==========================================
def draw_landmarks_and_hud(frame, landmarks, left_pt, right_pt,
                           confirmed_status, duration_sec, abnormal_count,
                           eye_dist_ratio, tilt_angle, avg_ear, fps):
    h, w, _ = frame.shape

    # 478개 얼굴 랜드마크 및 눈 기준선 표시
    if landmarks is not None:
        for lm in landmarks:
            cx, cy = int(lm.x * w), int(lm.y * h)
            cv2.circle(frame, (cx, cy), 1, (0, 255, 180), -1)

        for idx in RIGHT_EYE_IDX + LEFT_EYE_IDX:
            ex, ey = int(landmarks[idx].x * w), int(landmarks[idx].y * h)
            cv2.circle(frame, (ex, ey), 2, (0, 255, 255), -1)

        cv2.line(frame,
                 (int(left_pt[0]), int(left_pt[1])),
                 (int(right_pt[0]), int(right_pt[1])),
                 (255, 200, 0), 2)

    # 좌측 상단 반투명 정보 패널 (보고서 캡처용)
    overlay = frame.copy()
    cv2.rectangle(overlay, (10, 10), (355, 165), (20, 20, 20), -1)
    cv2.addWeighted(overlay, 0.65, frame, 0.35, 0, frame)

    color = STATUS_COLORS.get(confirmed_status, (255, 255, 255))
    cv2.putText(frame, f'STATUS: {confirmed_status}', (20, 40),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8, color, 2, cv2.LINE_AA)
    cv2.putText(frame, f'Eye Ratio : {eye_dist_ratio:.3f} (Th > {TOO_CLOSE_RATIO_TH})',
                (20, 68), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (240, 240, 240), 1, cv2.LINE_AA)
    cv2.putText(frame, f'Head Tilt : {tilt_angle:.1f} deg (Th >= {TILT_ANGLE_TH})',
                (20, 92), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (240, 240, 240), 1, cv2.LINE_AA)
    cv2.putText(frame, f'Eye EAR   : {avg_ear:.3f} (Th < {EAR_TH})',
                (20, 116), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (240, 240, 240), 1, cv2.LINE_AA)
    cv2.putText(frame, f'Duration: {duration_sec}s | Abnormal: {abnormal_count} | FPS: {fps:.1f}',
                (20, 145), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 220, 255), 1, cv2.LINE_AA)


# ==========================================
# 5. 메인 실행 루프
# ==========================================
def main():
    if not os.path.exists(args.model):
        print(f'[ERROR] 모델 파일을 찾을 수 없습니다: {args.model}')
        print('face_landmarker.task 파일을 이 파이썬 스크립트와 같은 폴더에 배치하세요.')
        return

    # MediaPipe Face Landmarker 초기화 (VIDEO 모드)
    base_options = python.BaseOptions(model_asset_path=args.model)
    options = vision.FaceLandmarkerOptions(
        base_options=base_options,
        running_mode=vision.RunningMode.VIDEO,
        num_faces=1,
        min_face_detection_confidence=0.5,
        min_face_presence_confidence=0.5,
        min_tracking_confidence=0.5,
    )
    detector = vision.FaceLandmarker.create_from_options(options)

    cv2.ocl.setUseOpenCL(False)
    cap = cv2.VideoCapture(args.camera)
    if not cap.isOpened():
        print('[ERROR] 웹캠을 열 수 없습니다.')
        detector.close()
        return

    # 상태 유지 타이머 및 전송 제어 변수
    confirmed_status = 'NORMAL'
    status_start_time = time.time()
    candidate_status = 'NORMAL'
    candidate_start_time = time.time()
    abnormal_count = 0

    last_sent_status = None
    last_sent_time = 0.0
    program_start_time = time.time()
    last_timestamp_ms = -1

    try:
        while True:
            loop_start = time.time()
            ret, frame = cap.read()
            if not ret:
                break

            frame = cv2.flip(frame, 1)
            height, width, _ = frame.shape

            # OpenCV BGR -> MediaPipe RGB 변환
            rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)

            # 단조 증가 타임스탬프 보장 (VIDEO 모드 필수)
            timestamp_ms = int((time.time() - program_start_time) * 1000)
            if timestamp_ms <= last_timestamp_ms:
                timestamp_ms = last_timestamp_ms + 1
            last_timestamp_ms = timestamp_ms

            result = detector.detect_for_video(mp_image, timestamp_ms)

            landmarks = None
            left_pt = right_pt = (0, 0)
            eye_dist_ratio = tilt_angle = avg_ear = 0.0

            if result.face_landmarks:
                landmarks = result.face_landmarks[0]
                eye_dist_ratio, tilt_angle, avg_ear, left_pt, right_pt = analyze_vdt_metrics(
                    landmarks, width, height
                )
                raw_state = classify_raw_state(eye_dist_ratio, tilt_angle, avg_ear)
            else:
                raw_state = 'AWAY'

            # 지속 시간 필터링 (순간 움직임 오작동 방지)
            now = time.time()
            if raw_state != candidate_status:
                candidate_status = raw_state
                candidate_start_time = now

            if candidate_status != confirmed_status:
                elapsed_candidate = now - candidate_start_time
                if elapsed_candidate >= HOLD_TIME[candidate_status]:
                    confirmed_status = candidate_status
                    status_start_time = now
                    if confirmed_status in ('TOO_CLOSE', 'TILTED', 'EYE_FATIGUE'):
                        abnormal_count += 1

            duration_sec = int(now - status_start_time)

            # 상태 변경 즉시 또는 SEND_INTERVAL 주기로 Mobius 전송
            if (confirmed_status != last_sent_status) or (now - last_sent_time >= SEND_INTERVAL):
                vdt_payload = json.dumps({
                    'status': confirmed_status,
                    'duration': duration_sec,
                    'abnormal_count': abnormal_count,
                })
                send_cin(CONTAINER_NAME, vdt_payload)
                last_sent_status = confirmed_status
                last_sent_time = now

            fps = 1.0 / max(time.time() - loop_start, 1e-6)
            draw_landmarks_and_hud(
                frame, landmarks, left_pt, right_pt,
                confirmed_status, duration_sec, abnormal_count,
                eye_dist_ratio, tilt_angle, avg_ear, fps
            )

            cv2.imshow('VDT Face Monitor', frame)
            if cv2.waitKey(1) & 0xFF == ord('q'):
                break
    finally:
        cap.release()
        cv2.destroyAllWindows()
        detector.close()
        if upload_client is not None:
            upload_client.close()


if __name__ == '__main__':
    main()