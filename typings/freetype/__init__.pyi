from ctypes import Structure, _Pointer, c_ubyte

FT_LOAD_NO_BITMAP: int
FT_LOAD_NO_HINTING: int
FT_KERNING_UNFITTED: int
FT_RENDER_MODE_NORMAL: int

class FT_Outline(Structure): ...

class FT_Bitmap(Structure):
    rows: int
    width: int
    pitch: int
    buffer: _Pointer[c_ubyte]

class FT_Vector(Structure):
    x: int
    y: int

class BBox:
    xMin: int
    xMax: int
    yMin: int
    yMax: int

class Outline:
    _FT_Outline: FT_Outline
    def get_cbox(self) -> BBox: ...

class Bitmap:
    _FT_Bitmap: FT_Bitmap

class GlyphSlot:
    outline: Outline
    bitmap: Bitmap
    bitmap_left: int
    bitmap_top: int
    linearHoriAdvance: int
    def render(self, render_mode: int) -> None: ...

class Face:
    glyph: GlyphSlot
    ascender: int
    descender: int
    units_per_EM: int
    def __init__(self, path_or_stream: str) -> None: ...
    def set_char_size(self, width: int = 0, height: int = 0, hres: int = 72, vres: int = 72) -> None: ...
    def load_char(self, char: str, flags: int = ...) -> None: ...
    def get_kerning(self, left: str, right: str, mode: int = ...) -> FT_Vector: ...
