"""AI 上台報告教練：程式進入點，連接網頁、分析與 LED。"""

import time

from arduino.app_bricks.web_ui import WebUI
from arduino.app_utils import App, Bridge

from display import Display
from history import History
from owner import Owner
from refiner import Refiner
from session import CALIBRATING, RUNNING, SCORING, Session
from speech import Transcriber
from vision import HeadPose

# 瀏覽器只允許 HTTPS 網頁使用鏡頭和麥克風。
ui = WebUI(use_tls=True)
refiner = Refiner()
transcriber = Transcriber(refiner)
session = Session(transcriber)
vision = HeadPose()
display = Display(Bridge)
history = History()

owner = Owner()
clock_offset = 0.0  # 板子離線時時鐘可能不準，成績時間以筆電為準
sent_report: dict | None = None
report_message: dict | None = None


def _in_progress() -> bool:
    """有進行中的報告，或有還沒關掉的評分。"""
    return session.state in (CALIBRATING, RUNNING, SCORING) or session.report is not None


def on_claim(sid: str, data: dict) -> dict:
    """網頁每次連上時取得控制權。resume 為 True 代表同一個網頁斷線後重新連上。"""
    ok = owner.claim(sid, data["client"])
    if ok:
        if not data["resume"]:
            session.cancel()  # 網頁重新整理過，鏡頭已關閉，舊的報告無法繼續
        elif session.report and session.report is sent_report and not data["reported"]:
            ui.send_message("report", report_message, room=sid)  # 斷線時錯過的評分
        ui.send_message("history", history.records(), room=sid)
    return {"ok": ok, "kept": _in_progress(), "errors": [e for e in (vision.error, transcriber.error) if e]}


def on_disconnect(sid: str) -> None:
    owner.disconnect(sid)


def on_frame(sid: str, jpeg: bytes) -> dict | None:
    """處理一張畫面。網頁收到回覆才會送下一張，速度自動配合板子。"""
    if not owner.owns(sid):
        return None
    face = vision.detect(jpeg)
    session.add_pose(face and (face.yaw, face.pitch), usable=not vision.error)
    return {"box": face and face.box}


def on_audio(sid: str, data: dict) -> None:
    if owner.owns(sid):
        session.add_audio(int(data["seq"]), data["pcm"])


def on_start(sid: str, data: dict) -> None:
    global clock_offset
    if owner.owns(sid):
        clock_offset = float(data["now"]) - time.time()
        session.start(float(data["target"]))


def on_finish(sid: str, _data) -> None:
    if owner.owns(sid):
        session.finish()


def on_reset(sid: str, _data) -> None:
    if owner.owns(sid):
        session.cancel()


def on_clear_history(sid: str, _data) -> None:
    if owner.owns(sid):
        history.clear()
        ui.send_message("history", [], room=sid)


ui.on_disconnect(on_disconnect)
ui.on_message("claim", on_claim)
ui.on_message("frame", on_frame)
ui.on_message("audio", on_audio)
ui.on_message("start", on_start)
ui.on_message("finish", on_finish)
ui.on_message("reset", on_reset)
ui.on_message("clear_history", on_clear_history)


def loop() -> None:
    global sent_report, report_message
    if owner.release_if_lost(keep=_in_progress()):
        session.cancel()
    status = session.tick()
    display.show(status, session.report)
    status["leds"] = display.connected
    status["speech_model"] = refiner.message
    ui.send_message("status", status)
    if session.report is not sent_report:
        sent_report = session.report
        if sent_report:
            previous = history.records()[-1:]
            if sent_report["enough"]:  # 幾乎沒說話的紀錄沒有比較價值
                try:
                    history.add(sent_report, time.time() + clock_offset)
                except OSError as e:
                    ui.send_message("error", f"成績無法儲存：{e}")
            report_message = {**sent_report, "previous": previous[0] if previous else None}
            ui.send_message("report", report_message)
            ui.send_message("history", history.records())
    time.sleep(0.2)


App.run(user_loop=loop)
