"""A small off-screen Direct3D 11 painter, called through ctypes (ADR-160).

Direct3D 11 and its shader compiler are part of Windows, so this adds no package. It draws into a
picture in the graphics chip's memory and hands the finished pixels back; `layered.py` puts them on
the desktop. Without a graphics chip the same shaders run on the processor (Windows calls that
WARP), which is also what the tests on GitHub use.

COM objects are plain pointers here. A method is a slot in the object's table, in the order of
Microsoft's d3d11.h, so each slot number below names the method it stands for.

Every call must come from the thread that made the painter.
"""

from __future__ import annotations

import ctypes
import logging
from collections.abc import Callable
from ctypes import wintypes
from typing import Any

log = logging.getLogger(__name__)

# Compiling takes a sixth of a second, and the notch and its flying orb use the same programs.
_compiled: dict[tuple[bytes, str, str], bytes] = {}

HARDWARE, WARP = 1, 5  # D3D_DRIVER_TYPE
BGRA_SUPPORT = 0x20
SDK_VERSION = 7
FORMAT_BGRA8, FORMAT_R8 = 87, 61
USAGE_DEFAULT, USAGE_STAGING = 0, 3
BIND_CONSTANT, BIND_TEXTURE, BIND_TARGET = 4, 8, 32
CPU_READ = 0x20000
MAP_READ = 1
TRIANGLES = 4
SYSTEM32_ONLY = 0x800  # LOAD_LIBRARY_SEARCH_SYSTEM32: never a DLL lying in the current folder

UINT = ctypes.c_uint
FLOAT = ctypes.c_float
PTR = ctypes.c_void_p


def _struct(name: str, fields: str, kind: Any = UINT) -> type[ctypes.Structure]:
    return type(
        name, (ctypes.Structure,), {"_fields_": [(field, kind) for field in fields.split()]}
    )


TextureDesc = _struct(
    "TextureDesc", "width height mips slices format samples quality usage bind cpu misc"
)
BufferDesc = _struct("BufferDesc", "size usage bind cpu misc stride")
Region = _struct("Region", "left top front right bottom back")
Viewport = _struct("Viewport", "x y width height near far", FLOAT)


class Mapped(ctypes.Structure):
    _fields_ = (("data", PTR), ("row", UINT), ("depth", UINT))


class SamplerDesc(ctypes.Structure):
    _fields_ = (
        ("filter", UINT),
        ("u", UINT),
        ("v", UINT),
        ("w", UINT),
        ("bias", FLOAT),
        ("anisotropy", UINT),
        ("compare", UINT),
        ("border", FLOAT * 4),
        ("low", FLOAT),
        ("high", FLOAT),
    )


class TargetBlend(ctypes.Structure):
    _fields_ = (
        ("on", wintypes.BOOL),
        ("source", UINT),
        ("under", UINT),
        ("join", UINT),
        ("source_alpha", UINT),
        ("under_alpha", UINT),
        ("join_alpha", UINT),
        ("write", ctypes.c_uint8),
    )


class BlendDesc(ctypes.Structure):
    _fields_ = (
        ("to_coverage", wintypes.BOOL),
        ("separate", wintypes.BOOL),
        ("targets", TargetBlend * 8),
    )


class GUID(ctypes.Structure):
    _fields_ = (
        ("a", wintypes.DWORD),
        ("b", wintypes.WORD),
        ("c", wintypes.WORD),
        ("d", ctypes.c_uint8 * 8),
    )


# IDXGIDevice, which knows the adapter (the graphics chip) behind a device.
DXGI_DEVICE = GUID(
    0x54EC77FA, 0x1377, 0x44E6, (ctypes.c_uint8 * 8)(0x8C, 0x32, 0x88, 0xFD, 0x5F, 0x44, 0xC8, 0x4C)
)


def _method(thing: Any, slot: int, *types: Any, result: Any = ctypes.c_long) -> Callable[..., Any]:
    """The method in one slot of a COM object's table, with the object already filled in."""
    table = ctypes.cast(thing, ctypes.POINTER(ctypes.POINTER(PTR)))[0]
    call = ctypes.WINFUNCTYPE(result, PTR, *types)(table[slot])

    def bound(*args: Any) -> Any:
        answer = call(thing, *args)
        if result is ctypes.c_long and answer < 0:
            raise OSError(f"Direct3D said {answer & 0xFFFFFFFF:#010x} (slot {slot})")
        return answer

    return bound


class Direct3D:
    """A device, one picture to draw into, and one to read it back from."""

    def __init__(self, width: int, height: int, source: str, *, software: bool = False) -> None:
        self.width, self.height = width, height
        self.software = software
        self._made: list[Any] = []  # everything to give back, in the order it was made
        self._source = source.encode("ascii")
        self._library = ctypes.WinDLL("d3d11", winmode=SYSTEM32_ONLY)
        self._compiler = ctypes.WinDLL("d3dcompiler_47", winmode=SYSTEM32_ONLY)
        self._device, self._context = PTR(), PTR()
        try:
            self._open()
        except BaseException:
            self.close()
            raise

    def _open(self) -> None:
        answer = self._library.D3D11CreateDevice(
            None,
            UINT(WARP if self.software else HARDWARE),
            None,
            UINT(BGRA_SUPPORT),
            None,
            UINT(0),
            UINT(SDK_VERSION),
            ctypes.byref(self._device),
            None,
            ctypes.byref(self._context),
        )
        if answer < 0:
            raise OSError(f"no Direct3D 11 device ({answer & 0xFFFFFFFF:#010x})")
        self._made += [self._device, self._context]
        device, context = self._device, self._context
        nothing = {"result": None}
        self._create_buffer = _method(device, 3, PTR, PTR, PTR)
        self._create_texture = _method(device, 5, PTR, PTR, PTR)
        self._create_view = _method(device, 7, PTR, PTR, PTR)
        self._create_target = _method(device, 9, PTR, PTR, PTR)
        self._create_vertex = _method(device, 12, PTR, ctypes.c_size_t, PTR, PTR)
        self._create_pixel = _method(device, 15, PTR, ctypes.c_size_t, PTR, PTR)
        self._create_blend = _method(device, 20, PTR, PTR)
        self._create_sampler = _method(device, 23, PTR, PTR)
        self._vertex_buffers = _method(context, 7, UINT, UINT, PTR, **nothing)
        self._pixel_views = _method(context, 8, UINT, UINT, PTR, **nothing)
        self._pixel_shader = _method(context, 9, PTR, PTR, UINT, **nothing)
        self._pixel_samplers = _method(context, 10, UINT, UINT, PTR, **nothing)
        self._vertex_shader = _method(context, 11, PTR, PTR, UINT, **nothing)
        self._map = _method(context, 14, PTR, UINT, UINT, UINT, PTR)
        self._unmap = _method(context, 15, PTR, UINT, **nothing)
        self._pixel_buffers = _method(context, 16, UINT, UINT, PTR, **nothing)
        self._draw = _method(context, 21, UINT, UINT, UINT, UINT, **nothing)
        self._topology = _method(context, 24, UINT, **nothing)
        self._targets = _method(context, 33, UINT, PTR, PTR, **nothing)
        self._blend_state = _method(context, 35, PTR, PTR, UINT, **nothing)
        self._viewports = _method(context, 44, UINT, PTR, **nothing)
        self._copy = _method(context, 47, PTR, PTR, **nothing)
        self._update = _method(context, 48, PTR, UINT, PTR, PTR, UINT, UINT, **nothing)
        self._clear = _method(context, 50, PTR, PTR, **nothing)

        self._picture = self._texture(self.width, self.height, FORMAT_BGRA8, BIND_TARGET)
        self._copy_out = self._texture(self.width, self.height, FORMAT_BGRA8, 0, readable=True)
        self._target = self._make(self._create_target, self._picture, None)
        self._empty = (FLOAT * 4)()
        self._targets(1, ctypes.byref(self._target), None)
        self._viewports(1, ctypes.byref(Viewport(0, 0, self.width, self.height, 0, 1)))
        self._topology(TRIANGLES)
        # Colours arrive already multiplied by their alpha: what is on top, plus what shows through.
        one, rest, add = 2, 6, 1
        blend = BlendDesc()
        blend.targets[0] = TargetBlend(1, one, rest, add, one, rest, add, 15)
        self._blend_state(self._make(self._create_blend, ctypes.byref(blend)), None, 0xFFFFFFFF)

    def _make(self, create: Callable[..., Any], *args: Any) -> Any:
        thing = PTR()
        create(*args, ctypes.byref(thing))
        self._made.append(thing)
        return thing

    def _texture(
        self, width: int, height: int, form: int, bind: int, readable: bool = False
    ) -> Any:
        usage, cpu = (USAGE_STAGING, CPU_READ) if readable else (USAGE_DEFAULT, 0)
        desc = TextureDesc(width, height, 1, 1, form, 1, 0, usage, bind, cpu, 0)
        return self._make(self._create_texture, ctypes.byref(desc), None)

    @property
    def name(self) -> str:
        """What draws: "AMD Radeon(TM) Graphics", for example."""
        inner, adapter = PTR(), PTR()
        try:
            _method(self._device, 0, PTR, PTR)(ctypes.byref(DXGI_DEVICE), ctypes.byref(inner))
            _method(inner, 7, PTR)(ctypes.byref(adapter))
            about = (ctypes.c_uint8 * 304)()  # DXGI_ADAPTER_DESC: 128 letters, then numbers
            _method(adapter, 8, PTR)(about)
            return ctypes.wstring_at(ctypes.addressof(about))
        except OSError:
            return "unknown"
        finally:
            for thing in (adapter, inner):
                if thing:
                    _method(thing, 2, result=UINT)()

    # What a painter is made of

    def constants(self, floats: int, slot: int) -> Any:
        """A block of numbers the shaders read, always the whole block at once."""
        desc = BufferDesc(floats * 4, USAGE_DEFAULT, BIND_CONSTANT, 0, 0, 0)
        block = self._make(self._create_buffer, ctypes.byref(desc), None)
        self._vertex_buffers(slot, 1, ctypes.byref(block))
        self._pixel_buffers(slot, 1, ctypes.byref(block))
        return block

    def fill(self, block: Any, data: Any) -> None:
        self._update(block, 0, None, data, 0, 0)

    def sheet(self, width: int, height: int) -> Any:
        """A grey picture that shaders can read: where the letters are kept."""
        texture = self._texture(width, height, FORMAT_R8, BIND_TEXTURE)
        view = self._make(self._create_view, texture, None)
        self._pixel_views(0, 1, ctypes.byref(view))
        clamp, never, smooth = 3, 1, 0x14
        desc = SamplerDesc(smooth, clamp, clamp, clamp, 0, 1, never, (FLOAT * 4)(), 0, 0)
        sampler = self._make(self._create_sampler, ctypes.byref(desc))
        self._pixel_samplers(0, 1, ctypes.byref(sampler))
        return texture

    def write(self, sheet: Any, x: int, y: int, width: int, height: int, data: bytes) -> None:
        region = Region(x, y, 0, x + width, y + height, 1)
        self._update(sheet, 0, ctypes.byref(region), data, width, 0)

    def shader(self, vertex: str, pixel: str) -> tuple[Any, Any]:
        return (
            self._compile(vertex, "vs_4_0", self._create_vertex),
            self._compile(pixel, "ps_4_0", self._create_pixel),
        )

    def _compile(self, entry: str, profile: str, create: Callable[..., Any]) -> Any:
        key = self._source, entry, profile
        code = _compiled.get(key) or _compiled.setdefault(key, self._translate(entry, profile))
        return self._make(create, code, ctypes.c_size_t(len(code)), None)

    def _translate(self, entry: str, profile: str) -> bytes:
        code, errors = PTR(), PTR()
        answer = self._compiler.D3DCompile(
            self._source,
            ctypes.c_size_t(len(self._source)),
            None,
            None,
            None,
            entry.encode(),
            profile.encode(),
            UINT(0),
            UINT(0),
            ctypes.byref(code),
            ctypes.byref(errors),
        )
        try:
            if answer < 0:
                said = ctypes.string_at(_method(errors, 3, result=PTR)()) if errors else b""
                raise OSError(
                    f"the shader {entry} did not compile: {said.decode(errors='replace')}"
                )
            start = _method(code, 3, result=PTR)()
            return ctypes.string_at(start, _method(code, 4, result=ctypes.c_size_t)())
        finally:
            for blob in (code, errors):
                if blob:
                    _method(blob, 2, result=UINT)()

    # One picture

    def begin(self) -> None:
        self._clear(self._target, self._empty)

    def draw(self, shader: tuple[Any, Any], corners: int, copies: int = 1) -> None:
        self._vertex_shader(shader[0], None, 0)
        self._pixel_shader(shader[1], None, 0)
        self._draw(corners, copies, 0, 0)

    def finish(self) -> bytes:
        """The picture, row after row from the top: blue, green, red, alpha."""
        self._copy(self._copy_out, self._picture)
        mapped = Mapped()
        self._map(self._copy_out, 0, MAP_READ, 0, ctypes.byref(mapped))
        try:
            row = self.width * 4
            if mapped.row == row:
                return ctypes.string_at(mapped.data, row * self.height)
            return b"".join(
                ctypes.string_at(mapped.data + mapped.row * y, row) for y in range(self.height)
            )
        finally:
            self._unmap(self._copy_out, 0)

    def close(self) -> None:
        while self._made:
            _method(self._made.pop(), 2, result=UINT)()
