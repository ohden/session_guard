import sys
import xml.etree.ElementTree as ET

from sessionguard.toast import build_toast_xml, decode_payload, encode_payload, notify_command


def test_payload_roundtrip_with_newlines_and_quotes():
    title, message = "SessionGuard", '利用時間上限のため\n"あと5分"で & <ログアウト>'
    payload = encode_payload(title, message)
    assert payload.isascii() and " " not in payload
    assert decode_payload(payload) == (title, message)


def test_toast_xml_is_escaped_and_split_by_line():
    xml = build_toast_xml("A & B", "1行目 <x>\n\n2行目")
    root = ET.fromstring(xml)
    assert root.get("scenario") == "reminder"
    texts = [t.text for t in root.iter("text")]
    assert texts == ["A & B", "1行目 <x>", "2行目"]
    assert root.find("actions/action").get("activationType") == "system"


def test_notify_command_from_service_launcher():
    argv = [r"C:\Python\python.exe", "-I", r"C:\SG\sessionguard_service.py"]
    assert notify_command("abc", argv) == [sys.executable, "-I", r"C:\SG\sessionguard_service.py", "notify", "abc"]


def test_notify_command_from_module_debug():
    argv = ["python.exe", "-m", "sessionguard", "debug"]
    assert notify_command("abc", argv) == [sys.executable, "-m", "sessionguard", "notify", "abc"]
