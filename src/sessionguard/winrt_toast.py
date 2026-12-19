"""ctypes による WinRT トースト API の呼び出し

PyPI の winrt パッケージは DLL に署名がなく、Smart App Control が有効な PC ではブロックされる。
そのため、署名済みの python.exe に含まれる ctypes だけで Windows の API を直接呼び出す。
短命な補助プロセスで使うため、COM オブジェクトの解放は行わない（プロセス終了時に解放される）。
"""

import ctypes
import uuid
from ctypes import POINTER, byref, c_int32, c_uint32, c_void_p, c_wchar_p

_RO_INIT_MULTITHREADED = 1
_QUERY_INTERFACE = 0  # IUnknown::QueryInterface の vtable 上の位置
# WinRT のインターフェイスは IUnknown(3) + IInspectable(3) の後、6 番目から固有のメソッドが並ぶ
_LOAD_XML = 6  # IXmlDocumentIO::LoadXml
_CREATE_TOAST_NOTIFIER_WITH_ID = 7  # IToastNotificationManagerStatics::CreateToastNotifierWithId
_CREATE_TOAST_NOTIFICATION = 6  # IToastNotificationFactory::CreateToastNotification
_SHOW = 6  # IToastNotifier::Show

_IID_XML_DOCUMENT = "f7f3a506-1e87-42d6-bcfb-b8c809fa5494"
_IID_XML_DOCUMENT_IO = "6cd0e74e-ee65-4489-9ebf-ca43e87ba637"
_IID_TOAST_MANAGER_STATICS = "50ac103f-d235-4598-bbef-98fe4d1a3ad4"
_IID_TOAST_FACTORY = "04124b20-82c6-4229-b109-fd9ed4662b53"


def _guid(value: str):
    return ctypes.create_string_buffer(uuid.UUID(value).bytes_le, 16)


def _call(obj: c_void_p, index: int, *args) -> None:
    """COM オブジェクトの index 番目のメソッドを呼ぶ。失敗時は OSError（引数はすべてポインター）"""
    vtable = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
    prototype = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, *[c_void_p] * len(args))
    prototype(vtable[index])(obj, *args)


def _query(obj: c_void_p, iid: str) -> c_void_p:
    result = c_void_p()
    _call(obj, _QUERY_INTERFACE, _guid(iid), byref(result))
    return result


def show(app_id: str, xml: str) -> None:
    """トーストの XML を表示する"""
    combase = ctypes.OleDLL("combase")  # HRESULT が失敗なら OSError になる
    combase.RoInitialize.argtypes = [c_int32]
    combase.WindowsCreateString.argtypes = [c_wchar_p, c_uint32, c_void_p]
    combase.RoActivateInstance.argtypes = [c_void_p, c_void_p]
    combase.RoGetActivationFactory.argtypes = [c_void_p, c_void_p, c_void_p]

    def hstring(text: str) -> c_void_p:
        result = c_void_p()
        length = len(text.encode("utf-16-le")) // 2
        combase.WindowsCreateString(text, length, byref(result))
        return result

    def factory(class_name: str, iid: str) -> c_void_p:
        result = c_void_p()
        combase.RoGetActivationFactory(hstring(class_name), _guid(iid), byref(result))
        return result

    combase.RoInitialize(_RO_INIT_MULTITHREADED)

    doc = c_void_p()
    combase.RoActivateInstance(hstring("Windows.Data.Xml.Dom.XmlDocument"), byref(doc))
    _call(_query(doc, _IID_XML_DOCUMENT_IO), _LOAD_XML, hstring(xml))

    toast = c_void_p()
    toast_factory = factory("Windows.UI.Notifications.ToastNotification", _IID_TOAST_FACTORY)
    _call(toast_factory, _CREATE_TOAST_NOTIFICATION, _query(doc, _IID_XML_DOCUMENT), byref(toast))

    notifier = c_void_p()
    manager = factory("Windows.UI.Notifications.ToastNotificationManager", _IID_TOAST_MANAGER_STATICS)
    _call(manager, _CREATE_TOAST_NOTIFIER_WITH_ID, hstring(app_id), byref(notifier))
    _call(notifier, _SHOW, toast)
