"""Vérification Windows Hello pour une opération sensible d'une application desktop."""

from __future__ import annotations

from collections.abc import Callable
import ctypes
import os
import uuid

from PySide6.QtCore import QObject, QTimer, Signal

_VERIFIER_CLASS = "Windows.Security.Credentials.UI.UserConsentVerifier"
_VERIFIER_INTEROP_IID = uuid.UUID("39e050c3-4e74-441a-8dc0-b81104df949c")
_ASYNC_INFO_IID = uuid.UUID("00000036-0000-0000-c000-000000000046")
_VERIFICATION_OPERATION_IID = uuid.UUID("fd596ffd-2318-558f-9dbe-d21df43764a5")
_VERIFIED = 0
_STARTED = 0
_COMPLETED = 1


class _Guid(ctypes.Structure):
    _fields_ = [
        ("data1", ctypes.c_uint32),
        ("data2", ctypes.c_uint16),
        ("data3", ctypes.c_uint16),
        ("data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_uuid(cls, value: uuid.UUID) -> _Guid:
        return cls.from_buffer_copy(value.bytes_le)


def _check_hresult(result: int) -> None:
    if result < 0:
        raise OSError(f"Échec de l'appel Windows Runtime (HRESULT 0x{result & 0xFFFFFFFF:08X}).")


def _com_method(interface: ctypes.c_void_p, slot: int, result_type, *argument_types):
    vtable = ctypes.cast(
        interface,
        ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)),
    ).contents
    function = ctypes.WINFUNCTYPE(
        result_type,
        ctypes.c_void_p,
        *argument_types,
    )(vtable[slot])
    return lambda *args: function(interface, *args)


def _release_com_object(interface: ctypes.c_void_p) -> None:
    if interface:
        _com_method(interface, 2, ctypes.c_uint32)()


class _WindowsHelloRequest(QObject):
    completed = Signal(bool, str)

    def __init__(self, hwnd: int, message: str, parent: QObject) -> None:
        super().__init__(parent)
        self._operation = ctypes.c_void_p()
        self._async_info = ctypes.c_void_p()
        self._combase = None
        self._ro_initialized = False
        self._finished = False
        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._poll)
        self._start(hwnd, message)
        self._timer.start()

    def _start(self, hwnd: int, message: str) -> None:
        from ctypes import POINTER, byref, c_int32, c_uint32, c_void_p, wintypes

        combase = ctypes.WinDLL("combase", use_last_error=True)
        create_string = combase.WindowsCreateString
        create_string.argtypes = [wintypes.LPCWSTR, c_uint32, POINTER(c_void_p)]
        create_string.restype = c_int32
        delete_string = combase.WindowsDeleteString
        delete_string.argtypes = [c_void_p]
        delete_string.restype = c_int32
        get_factory = combase.RoGetActivationFactory
        get_factory.argtypes = [c_void_p, POINTER(_Guid), POINTER(c_void_p)]
        get_factory.restype = c_int32
        initialize = combase.RoInitialize
        initialize.argtypes = [wintypes.DWORD]
        initialize.restype = c_int32

        class_name = c_void_p()
        hstring_message = c_void_p()
        factory = c_void_p()
        operation_ready = False
        try:
            init_result = initialize(0)
            if init_result >= 0:
                self._combase = combase
                self._ro_initialized = True
            elif init_result != -2147417850:
                _check_hresult(init_result)
            _check_hresult(create_string(_VERIFIER_CLASS, len(_VERIFIER_CLASS), byref(class_name)))
            message_length = len(message.encode("utf-16-le")) // 2
            _check_hresult(create_string(message, message_length, byref(hstring_message)))
            _check_hresult(
                get_factory(
                    class_name,
                    byref(_Guid.from_uuid(_VERIFIER_INTEROP_IID)),
                    byref(factory),
                )
            )
            request_verification = _com_method(
                factory,
                6,
                c_int32,
                wintypes.HWND,
                c_void_p,
                POINTER(_Guid),
                POINTER(c_void_p),
            )
            _check_hresult(
                request_verification(
                    hwnd,
                    hstring_message,
                    byref(_Guid.from_uuid(_VERIFICATION_OPERATION_IID)),
                    byref(self._operation),
                )
            )
            query_interface = _com_method(
                self._operation,
                0,
                c_int32,
                POINTER(_Guid),
                POINTER(c_void_p),
            )
            _check_hresult(
                query_interface(
                    byref(_Guid.from_uuid(_ASYNC_INFO_IID)),
                    byref(self._async_info),
                )
            )
            operation_ready = True
        finally:
            _release_com_object(factory)
            if class_name:
                delete_string(class_name)
            if hstring_message:
                delete_string(hstring_message)
            if not operation_ready:
                _release_com_object(self._async_info)
                _release_com_object(self._operation)
                self._async_info = ctypes.c_void_p()
                self._operation = ctypes.c_void_p()
                self._uninitialize_apartment()

    def _poll(self) -> None:
        from ctypes import byref, c_int32

        status = c_int32()
        try:
            get_status = _com_method(self._async_info, 7, c_int32, ctypes.POINTER(c_int32))
            _check_hresult(get_status(byref(status)))
            if status.value == _STARTED:
                return
            if status.value != _COMPLETED:
                self._finish(False, "La vérification Windows Hello a été annulée ou a échoué.")
                return

            result = c_int32()
            get_results = _com_method(self._operation, 8, c_int32, ctypes.POINTER(c_int32))
            _check_hresult(get_results(byref(result)))
        except OSError as exc:
            self._finish(False, f"Windows Hello n'a pas pu vérifier votre identité : {exc}")
            return

        if result.value == _VERIFIED:
            self._finish(True, "")
        else:
            self._finish(False, "Windows Hello n'a pas confirmé votre identité.")

    def _finish(self, verified: bool, message: str) -> None:
        if self._finished:
            return
        self._finished = True
        self._timer.stop()
        _release_com_object(self._async_info)
        _release_com_object(self._operation)
        self._async_info = ctypes.c_void_p()
        self._operation = ctypes.c_void_p()
        self._uninitialize_apartment()
        self.completed.emit(verified, message)
        self.deleteLater()

    def _uninitialize_apartment(self) -> None:
        if self._ro_initialized and self._combase is not None:
            uninitialize = self._combase.RoUninitialize
            uninitialize.argtypes = []
            uninitialize.restype = None
            uninitialize()
            self._ro_initialized = False


class WindowsHelloVerifier(QObject):
    """Affiche la demande Windows Hello sans bloquer la boucle d'événements Qt."""

    def request_verification(
        self,
        hwnd: int,
        message: str,
        callback: Callable[[bool, str], None],
    ) -> None:
        if os.name != "nt":
            callback(False, "Windows Hello est disponible uniquement sous Windows.")
            return
        try:
            request = _WindowsHelloRequest(hwnd, message, self)
        except (OSError, AttributeError, ValueError) as exc:
            callback(False, f"Windows Hello est indisponible : {exc}")
            return
        request.completed.connect(callback)
