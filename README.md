# VDT 증후군 예방 AIoT 모니터링 및 마인크래프트 디지털 트윈 시스템

라즈베리파이 5 기반 MediaPipe 478 얼굴 랜드마크 분석과 oneM2M 표준 플랫폼(Mobius), 마인크래프트(Minecraft) 디지털 트윈을 연동하여 사용자의 자세와 눈 피로를 실시간으로 모니터링하고 시각화하는 AIoT 프로젝트입니다.

## 주요 기능
- **실시간 엣지 AI 자세·눈 피로 분석 (`vdt_face_monitor.py`)**
  - 라즈베리파이 5 + USB 웹캠(640×480, MJPG) 환경에서 38~44 FPS로 478개 3D 얼굴 랜드마크 추적
  - 5가지 VDT 상태 판별: `NORMAL`, `TOO_CLOSE`, `TILTED`, `EYE_FATIGUE`, `AWAY`
- **oneM2M 표준 IoT 연동 (`conf.js`)**
  - nCube-Thyme 로컬 TAS(TCP 3105)를 통해 Mobius 서버(`/Mobius/AIot-Demo/vdt_status`)에 JSON 상태 데이터 적재
  - `sub_vdt` 구독 및 Mosquitto MQTT 브로커(1883)를 통한 실시간 이벤트 발행
- **마인크래프트 디지털 트윈 시각화 (`minecraft_vdt_control.py`)**
  - `NORMAL`: 경고 구역 초기화 및 에메랄드 건강 타워 성장
  - `TOO_CLOSE`: 3×3 유리 장벽 및 빨간 양털 경고 테두리 생성
  - `TILTED`: 노랑·주황 대각선 계단형 경고 블록 생성
  - `EYE_FATIGUE`: 얼음 기둥 및 파란 양털 휴식 아치 생성
  - `AWAY`: 경고 구역 정리 및 모니터링 일시정지 알림

## 파일 구성
- `vdt_face_monitor.py`: 라즈베리파이 5용 MediaPipe Face Landmarker 기반 VDT 상태 판별 및 TCP 전송 스크립트
- `conf.js`: nCube-Thyme용 oneM2M 리소스(`vdt_status`) 및 Mobius 서버 연동 설정 파일
- `minecraft_vdt_control.py`: PC용 MQTT 구독 및 마인크래프트(Spigot + RaspberryJuice) 블록 제어 스크립트

## 실행 환경 및 설치
### 1. Raspberry Pi 5 (Edge AIoT)
```bash
pip install mediapipe opencv-python numpy
python3 vdt_face_monitor.py
```
*(별도 터미널에서 `node thyme.js` 실행)*

### 2. Windows PC (Mobius & Minecraft Digital Twin)
```bash
pip install paho-mqtt requests mcpi
python minecraft_vdt_control.py
```
*(Mobius 서버, Mosquitto MQTT 브로커, Spigot + RaspberryJuice 서버 실행 필요)*

## 데모 영상
- YouTube: https://youtu.be/Et8yAeD1h0Q
> **참고 (영상 구성 안내):**  
> 본 데모 영상은 라즈베리파이 5와 웹캠 반납 전, 실제 엣지 디바이스와 마인크래프트 간 실시간 연동을 중심으로 촬영되었습니다. 촬영 당시 노트북 백그라운드에서 Mobius 서버(7579)와 Mosquitto MQTT 브로커(1883)가 동시 구동 중이었으며, 화면에 직접 노출되지 않은 IoT 서버 및 KETI 리소스 브라우저(`vdt_status`, `sub_vdt`)의 실제 동작 검증 자료는 영상 앞뒤에 아키텍처와 리소스 모니터 캡처 화면으로 보완하여 첨부하였습니다.