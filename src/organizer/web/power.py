"""NVIDIA DRS for one executable. Never write the base or global profile."""
from contextlib import contextmanager
import ctypes as c
from pathlib import Path
import subprocess
import threading

# NVIDIA public NVAPI SDK: nvapi.h, nvapi_interface.h and NvApiDriverSettings.h.
# The DWORD arm of NVDRS_SETTING uses the same storage as the binary arm.
U = c.c_uint32
H = c.c_void_p
Name = c.c_wchar * 2048
PSTATE = 0x1057EB71
PREFER_MAX = 1
LOCK = threading.Lock()


class Record(c.Structure):
    def __init__(self):
        super().__init__()
        self.version = c.sizeof(self) | (1 << 16)


class App(Record):
    _fields_ = [("version",U),("predefined",U),("name",Name),("friendly",Name),("launcher",Name)]


class Profile(Record):
    _fields_ = [("version",U),("name",Name),("gpu",U),("predefined",U),("apps",U),("settings",U)]


class Setting(Record):
    _fields_ = [("version",U),("name",Name),("key",U),("kind",U),("location",U),
                ("predefined",U),("has_default",U),("default",U*1025),("value",U*1025)]


def executable():
    path = c.create_unicode_buffer(32768)
    if not c.windll.kernel32.GetModuleFileNameW(None,path,len(path)):
        raise ValueError("无法识别运行程序")
    return Path(path.value).name.lower()


class Driver:
    def __init__(self):
        self.lib = c.CDLL("nvapi64.dll",winmode=0x800)  # System32 only
        self.query = self.lib.nvapi_QueryInterface
        self.query.restype = H
        self.query.argtypes = [U]
        self.session = H()

    def call(self, api, *args, missing=None):
        address = self.query(api)
        if not address:
            raise ValueError("当前驱动不支持 NVIDIA 程序电源设置")
        fn = c.CFUNCTYPE(c.c_int,*([H]*len(args)))(address)
        status = fn(*args)
        if status == missing:
            return False
        if status:
            raise ValueError(f"NVIDIA 驱动拒绝操作（{status}），请检查驱动和权限")
        return True

    def set_mode(self,exe,mode):
        handle,current = self.inspect(exe)
        if mode == current:
            return
        if mode == "high":
            if handle is None:
                profile,handle = Profile(),H()
                profile.name = profile_name(exe)
                self.call(0xcc176068,self.session,c.byref(profile),c.byref(handle))
                app = App()
                app.name = exe
                app.friendly = "LPO"
                self.call(0x4347a9de,self.session,handle,c.byref(app))
            setting = Setting()
            setting.key = PSTATE
            setting.value[0] = PREFER_MAX
            self.call(0x577dd202,self.session,handle,c.byref(setting))
        elif mode == "default" and handle is not None and current == "high":
            # Remove just the override. Do not reset other settings or profiles.
            self.call(0xe4a26362,self.session,handle,PSTATE)
        else:
            raise ValueError("无效的电源模式")

    def inspect(self,exe):
        record = self.find(exe)
        if record is None:
            return None,"default"
        handle,app,profile,setting = record
        if (not handle.value or app.name.lower()!=exe or app.predefined or profile.predefined
                or profile.name!=profile_name(exe) or profile.apps!=1 or app.friendly!="LPO"):
            raise ValueError("该程序已有独立或共享的 NVIDIA 配置。请在 NVIDIA 控制面板管理，LPO 不会覆盖。")
        if setting is None or setting.location!=0 or setting.predefined:
            return handle,"default"
        if setting.kind!=0 or setting.value[0]!=PREFER_MAX:
            raise ValueError("驱动中的电源设置已被外部修改，请在 NVIDIA 控制面板核对")
        return handle,"high"

    def find(self, exe):
        handle, app = H(), App()
        if not self.call(0xeee566b2,self.session,c.c_wchar_p(exe),c.byref(handle),c.byref(app),missing=-166):
            return None
        profile, setting = Profile(), Setting()
        self.call(0x61cd6fd6,self.session,handle,c.byref(profile))
        found = self.call(0x73bf8338,self.session,handle,PSTATE,c.byref(setting),missing=-160)
        return handle,app,profile,setting if found else None


@contextmanager
def session():
    driver = Driver()
    driver.call(0x0150e828)
    try:
        driver.call(0x0694d52e,c.byref(driver.session))
        try:
            driver.call(0x375dbd6b,driver.session)
            yield driver
        finally:
            driver.call(0xdad9cff8,driver.session)
    finally:
        driver.call(0xd22bdd7e)


def profile_name(exe):
    return "LPO - "+exe


def telemetry():
    directory = c.create_unicode_buffer(32768)
    if not c.windll.kernel32.GetSystemDirectoryW(directory,len(directory)):
        return []
    try:
        result = subprocess.run([str(Path(directory.value)/"nvidia-smi.exe"),
            "--query-gpu=name,pstate,clocks.sm,power.draw,utilization.gpu,memory.free",
            "--format=csv,noheader,nounits"],capture_output=True,timeout=4,check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,text=True,errors="replace")
    except (OSError,subprocess.SubprocessError):
        return []
    return [row.split(", ") for row in result.stdout.splitlines() if row.count(", ")==5]


def control(request=None):
    # The client never supplies a process name, profile handle or driver value.
    exe=executable()
    if request is not None and (request.get("mode") not in ("high","default")
                                or request.get("confirm") is not True):
        raise ValueError("请先确认程序电源设置")
    with LOCK:
        try:
            if request is not None:
                with session() as driver:
                    driver.set_mode(exe,request["mode"])
                    driver.call(0xfcbc7e14,driver.session)
            with session() as driver:
                _,mode=driver.inspect(exe)
            if request is not None and mode!=request["mode"]:
                raise ValueError("驱动回读与请求不符，请刷新或在 NVIDIA 控制面板核对")
        except (OSError,AttributeError,ValueError) as error:
            reason=str(error) if isinstance(error,ValueError) else "未检测到可用的 NVIDIA 64 位驱动接口"
            if request is not None:
                raise ValueError(reason) from error
            return dict(exe=exe,mode="unavailable",reason=reason,gpus=telemetry())
    return dict(exe=exe,mode=mode,gpus=telemetry())
