"""Lock the actual Windows file during verification and disposition."""
import ctypes as c
from ctypes import wintypes as w
from contextlib import contextmanager
import hashlib
import msvcrt
import os
from pathlib import Path
import shutil

from .. import scan

kernel=c.WinDLL("kernel32",use_last_error=True)
create=kernel.CreateFileW
create.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,c.c_void_p,w.DWORD,w.DWORD,w.HANDLE]
create.restype=w.HANDLE
set_info=kernel.SetFileInformationByHandle
set_info.argtypes=[w.HANDLE,c.c_int,c.c_void_p,w.DWORD]
set_info.restype=w.BOOL
close=kernel.CloseHandle
close.argtypes=[w.HANDLE]
drive_type=kernel.GetDriveTypeW
drive_type.argtypes=[w.LPCWSTR]
drive_type.restype=w.UINT


def safe(value):
    path=Path(value)
    if not path.is_absolute() or drive_type(path.anchor) not in (2,3):
        raise ValueError("仅支持本机磁盘")
    if any(":" in part or part.endswith((" ",".")) or os.path.isreserved(part)
           for part in path.parts[1:]):
        raise ValueError("路径包含不安全的文件名")
    return scan.local(path)


def digest(stream):
    stream.seek(0)
    result=hashlib.file_digest(stream,"sha256").hexdigest()
    stream.seek(0)
    return result


@contextmanager
def locked(path,expected,sha,remove=False):
    path=safe(path)
    # GENERIC_READ, optional DELETE, share read only, OPEN_EXISTING, OPEN_REPARSE_POINT.
    handle=create(str(path),0x80000000 | (0x10000 if remove else 0),1,None,3,0x00200000,None)
    if handle==w.HANDLE(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        fd=msvcrt.open_osfhandle(handle,os.O_RDONLY|os.O_BINARY)
    except BaseException:
        close(handle)
        raise
    with os.fdopen(fd,"rb") as stream:
        sig=scan.signature(safe(path))
        info=os.fstat(fd)
        if info.st_nlink!=1 or scan.identity(info)!=sig[0] or list(sig)!=list(expected):
            raise ValueError(f"文件被替换、属性变化或存在硬链接：{path}")
        if digest(stream)!=sha:
            raise ValueError(f"内容校验不一致：{path}")
        yield stream


def dispose(stream):
    # FileDispositionInfo is bound to the verified open handle, not a second path lookup.
    flag=w.BOOL(True)
    if not set_info(msvcrt.get_osfhandle(stream.fileno()),4,c.byref(flag),c.sizeof(flag)):
        raise c.WinError(c.get_last_error())


def publish(source,temp,target,sha):
    temp,target=safe(temp),safe(target)
    if temp.parent!=target.parent:
        raise ValueError("临时文件必须与目标同目录")
    with temp.open("xb") as out:
        shutil.copyfileobj(source,out,1024*1024)
        out.flush()
        os.fsync(out.fileno())
    sig=scan.signature(temp)
    with locked(temp,sig,sha):
        pass
    # Windows os.rename never replaces an existing file.
    os.rename(safe(temp),safe(target))
    published=scan.signature(target)
    # NTFS can reuse the previous creation time when restoring a name.
    if published[:3]!=sig[:3]:
        raise ValueError("目标身份变化，保留源文件并暂停")
    with locked(target,published,sha):
        pass
    return list(published)
