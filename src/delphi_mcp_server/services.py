"""Locale-independent, read-only SCM evidence. No service configuration changes."""

import ctypes
from ctypes import wintypes as W


class ServiceStatus(ctypes.Structure):
    _fields_ = [
        (name, W.DWORD)
        for name in (
            "service_type",
            "current_state",
            "controls_accepted",
            "win32_exit_code",
            "service_exit_code",
            "checkpoint",
            "wait_hint",
            "process_id",
            "service_flags",
        )
    ]


class ServiceConfig(ctypes.Structure):
    _fields_ = [
        ("service_type", W.DWORD),
        ("start_type", W.DWORD),
        ("error_control", W.DWORD),
        ("binary_path", W.LPWSTR),
        ("load_order_group", W.LPWSTR),
        ("tag_id", W.DWORD),
        ("dependencies", W.LPWSTR),
        ("account", W.LPWSTR),
        ("display_name", W.LPWSTR),
    ]


def scm_api():
    api = ctypes.WinDLL("advapi32", use_last_error=True)
    signatures = {
        "OpenSCManagerW": ([W.LPCWSTR, W.LPCWSTR, W.DWORD], W.HANDLE),
        "OpenServiceW": ([W.HANDLE, W.LPCWSTR, W.DWORD], W.HANDLE),
        "CloseServiceHandle": ([W.HANDLE], W.BOOL),
        "QueryServiceStatusEx": (
            [W.HANDLE, W.DWORD, ctypes.c_void_p, W.DWORD, ctypes.POINTER(W.DWORD)],
            W.BOOL,
        ),
        "QueryServiceConfigW": (
            [W.HANDLE, ctypes.c_void_p, W.DWORD, ctypes.POINTER(W.DWORD)],
            W.BOOL,
        ),
    }
    for name, (arguments, result) in signatures.items():
        function = getattr(api, name)
        function.argtypes, function.restype = arguments, result
    return api


def query_status(api, handle):
    status, needed = ServiceStatus(), W.DWORD()
    if not api.QueryServiceStatusEx(
        handle, 0, ctypes.byref(status), ctypes.sizeof(status), ctypes.byref(needed)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    result = {name: getattr(status, name) for name, _ in status._fields_}
    result["state"] = {
        1: "stopped",
        2: "start_pending",
        3: "stop_pending",
        4: "running",
        5: "continue_pending",
        6: "pause_pending",
        7: "paused",
    }.get(status.current_state, "unknown")
    return result


def service_evidence(name):
    if not name or "\0" in name:
        raise ValueError("service_name required")
    api = scm_api()
    manager = api.OpenSCManagerW(None, None, 1)
    if not manager:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        handle = api.OpenServiceW(manager, name, 0x5)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            status = query_status(api, handle)
            needed = W.DWORD()
            api.QueryServiceConfigW(handle, None, 0, ctypes.byref(needed))
            if not 0 < needed.value <= 65536:
                raise ctypes.WinError(ctypes.get_last_error())
            buffer = ctypes.create_string_buffer(needed.value)
            if not api.QueryServiceConfigW(
                handle, buffer, len(buffer), ctypes.byref(needed)
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            config = ctypes.cast(buffer, ctypes.POINTER(ServiceConfig)).contents
            return {
                **status,
                "config": {
                    key: getattr(config, key)
                    for key in (
                        "service_type",
                        "start_type",
                        "error_control",
                        "binary_path",
                        "account",
                        "display_name",
                    )
                },
            }
        finally:
            api.CloseServiceHandle(handle)
    finally:
        api.CloseServiceHandle(manager)
