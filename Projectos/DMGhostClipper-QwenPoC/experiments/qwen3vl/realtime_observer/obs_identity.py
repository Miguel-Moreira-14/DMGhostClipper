"""Confirm the OBS process at the remote end of this exact Windows connection."""
import ctypes as c
import json
import os
import socket
import struct
from pathlib import Path


def obs_peer(sock):
    """Match the established server socket, not just a listener on the port."""
    if sock.getpeername()!=('127.0.0.1',4455) or sock.getsockname()[0]!='127.0.0.1':
        return False
    table = c.WinDLL('iphlpapi').GetExtendedTcpTable
    size = c.c_ulong()
    for _ in range(3):
        buf = c.create_string_buffer(size.value)
        rc = table(buf,c.byref(size),False,socket.AF_INET,5,0)
        if rc==0:
            break
        if rc!=122:
            return False
    else:
        return False
    local = socket.inet_aton('127.0.0.1')
    for index in range(struct.unpack_from('<I',buf)[0]):
        state,ip,port,remote,peer,pid = struct.unpack_from('<I4sI4sII',buf,4+index*24)
        if (state!=5 or ip!=local or remote!=local or socket.ntohs(port)!=4455
                or socket.ntohs(peer)!=sock.getsockname()[1]):
            continue
        kernel = c.WinDLL('kernel32')
        kernel.OpenProcess.restype = c.c_void_p
        handle = kernel.OpenProcess(0x1000,False,pid)
        if not handle:
            return False
        try:
            path = c.create_unicode_buffer(32768)
            length = c.c_ulong(len(path))
            if not kernel.QueryFullProcessImageNameW(c.c_void_p(handle),0,path,c.byref(length)):
                return False
            return Path(path.value)==Path(os.environ['ProgramFiles'])/'obs-studio/bin/64bit/obs64.exe'
        finally:
            kernel.CloseHandle(c.c_void_p(handle))
    return False


def local_response(sock, salt, challenge):
    from obs_ws import build_authentication, ObsWebSocketError
    try:
        if not obs_peer(sock):
            raise PermissionError()
        path = Path(os.environ['APPDATA']) / 'obs-studio/plugin_config/obs-websocket/config.json'
        if path.resolve() != path:
            raise PermissionError()
        settings = json.loads(path.read_text(encoding="utf-8-sig"))
        if settings.get("server_port") != 4455 or settings.get("auth_required") is not True:
            raise PermissionError()
        return build_authentication(settings["server_password"], salt, challenge)
    except Exception:
        raise ObsWebSocketError("Não foi possível autenticar o OBS local verificado.") from None
