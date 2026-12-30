"""Draws the notch on the graphics chip (ADR-160).

The panel is not a picture but a distance: for every pixel the shader works out how far it is from
each drop and joins those distances softly. That is what makes two drops grow a neck between them
and snap apart, at no extra cost. Dots, buttons, and rings are drawn the same way, so their edges
are smooth at any place and size. Letters are painted once by Pillow into a sheet and reused.
"""

from __future__ import annotations

import logging
import struct
from typing import Any

from jarvis.notch.draw import letters
from jarvis.notch.orb import RGB
from jarvis.notch.scene import Scene
from jarvis.platform.direct3d import Direct3D

log = logging.getLogger(__name__)

MAX_BLOBS, MAX_MARKS, MAX_WORDS = 8, 256, 96
FILL: RGB = (13, 15, 24)
RIM_SHARE, SHADE = 0.55, 0.30
HALO = 40.0  # how far the light and the shadow reach: the window must have room for it
SHEET = 1024

SOURCE = """
cbuffer Frame : register(b0) {
  float4 S;       // the window's width and height in pixels, the scale, how many drops
  float4 Fill;
  float4 Rim;     // colour, strength
  float4 Glow;    // colour, strength
  float4 Look;    // shadow, reach of the halo, seconds for the waves
  float4 B[8];    // middle, half size
  float4 Q[8];    // corner radius, pull
};
cbuffer Marks : register(b1) { float4 M[768]; };   // box; colour; radius, ring, share, clip
cbuffer Words : register(b2) { float4 T[384]; };   // box; place on the sheet; colour; clip
Texture2D Sheet : register(t0);
SamplerState Smooth : register(s0);

float box(float2 p, float4 b, float r) {
  r = min(r, min(b.z, b.w));
  float2 q = abs(p - b.xy) - b.zw + r;
  return min(max(q.x, q.y), 0) + length(max(q, 0)) - r;
}
float join(float a, float b, float k) {
  float h = max(k - abs(a - b), 0) / k;
  return min(a, b) - h * h * k * 0.25;
}
float inside(float2 p, float which) {
  if (which < 0) return 1;
  int i = (int)which;
  float soft = 0.75 / S.z;
  return 1 - smoothstep(-soft, soft, box(p, B[i], Q[i].x));
}
float4 place(float2 p) { return float4(p.x / S.x * 2 - 1, 1 - p.y / S.y * 2, 0, 1); }
static const float2 Corner[6] = {
  float2(0, 0), float2(1, 0), float2(0, 1), float2(0, 1), float2(1, 0), float2(1, 1)
};

float4 whole(uint i : SV_VertexID) : SV_Position {
  return float4(i == 2 ? 3 : -1, i == 1 ? 3 : -1, 0, 1);
}
float4 liquid(float4 at : SV_Position) : SV_Target {
  float2 p = at.xy / S.z;
  float d = p.y + 2;   // the edge of the screen, which the drops hang from
  float e = 10000;     // the drops alone: the edge of the screen does not glow
  for (int i = 0; i < (int)S.w; i++) {
    if (B[i].z < 0.2 || B[i].w < 0.2) continue;
    float b = box(p, B[i], Q[i].x);
    d = join(d, b, Q[i].y);
    e = join(e, b, Q[i].y);
  }
  float soft = 0.75 / S.z, a = 1 - smoothstep(-soft, soft, d), o = max(e, 0);
  float reach = saturate(1 - o / Look.y);
  reach *= reach;
  float3 c = lerp(Fill.rgb, Rim.rgb, smoothstep(-2.2, -0.2, d) * Rim.a);
  c += Glow.rgb * Glow.a * 0.10 * exp(min(e, 0) / 16);
  float g = (exp(-o / 15) * 0.55 + exp(-o / 46) * 0.28) * Glow.a * (1 - a) * reach;
  float s = exp(-o / 12) * Look.x * (1 - a) * reach;
  return float4(c * a + Glow.rgb * g, min(1, a + s + g * 0.55));
}

struct Piece { float4 at : SV_Position; nointerpolation uint i : PIECE; float2 uv : PLACE; };

Piece mark(uint v : SV_VertexID, uint i : SV_InstanceID) {
  float4 b = M[i * 3];
  Piece o;
  o.uv = 0;
  o.i = i;
  o.at = place((b.xy + (Corner[v] * 2 - 1) * (b.zw + 1.5 / S.z)) * S.z);
  return o;
}
float4 marked(Piece o) : SV_Target {
  float2 p = o.at.xy / S.z;
  float4 b = M[o.i * 3], c = M[o.i * 3 + 1], m = M[o.i * 3 + 2];
  float d = box(p, b, m.x), soft = 0.75 / S.z, on = 1;
  if (m.y > 0) {
    float2 q = p - b.xy;
    d = abs(length(q) - (b.z - m.y * 0.5)) - m.y * 0.5;
    float turn = frac(atan2(q.x, -q.y) / 6.2831853 + 1);
    float along = (m.z - turn) * 6.2831853 * b.z;
    on = m.z >= 1 ? 1 : smoothstep(-soft, soft, along);
  } else if (m.z < 1) {   // filling up from the left, and it sloshes
    float y = p.y - b.y, sway = 5 * sin(y * 0.17 + Look.z * 9) + 2.5 * sin(y * 0.31 - Look.z * 13);
    float edge = b.x - b.z + m.z * (2 * b.z + 14) - 7 + sway * min(1, m.z * 8);
    on = m.z <= 0 ? 0 : 1 - smoothstep(-soft, soft, p.x - edge);
  }
  float a = (1 - smoothstep(-soft, soft, d)) * on * c.a * inside(p, m.w);
  return float4(c.rgb * a, a);
}

Piece word(uint v : SV_VertexID, uint i : SV_InstanceID) {
  float4 b = T[i * 4], u = T[i * 4 + 1];
  Piece o;
  o.i = i;
  o.uv = lerp(u.xy, u.zw, Corner[v]);
  o.at = place(lerp(b.xy, b.zw, Corner[v]));
  return o;
}
float4 written(Piece o) : SV_Target {
  float4 c = T[o.i * 4 + 2];
  float a = Sheet.Sample(Smooth, o.uv).r * c.a * inside(o.at.xy / S.z, T[o.i * 4 + 3].x);
  return float4(c.rgb * a, a);
}
"""


class Sheet:
    """Where each word sits on the one grey picture that holds them all. Full: start again."""

    def __init__(self, chip: Direct3D, side: int = SHEET) -> None:
        self._chip, self._side = chip, side
        self._texture = chip.sheet(side, side)
        self._places: dict[tuple[str, int, bool], tuple[int, int, int, int]] = {}
        self._x = self._y = self._row = 0

    def clear(self) -> None:
        self._places.clear()
        self._x = self._y = self._row = 0

    def find(self, text: str, px: int, strong: bool) -> tuple[int, int, int, int] | None:
        """(x, y, width, height) of the word on the sheet, or None when the sheet is full."""
        key = (text, px, strong)
        found = self._places.get(key)
        if found is not None:
            return found
        picture = letters(text, px, strong)
        w, h = min(picture.width, self._side - 2), min(picture.height, self._side - 2)
        if self._x + w + 2 > self._side:
            self._x, self._y, self._row = 0, self._y + self._row, 0
        if self._y + h + 2 > self._side:
            return None
        # An empty pixel on every side, so that a moving word never shows a piece of the next one.
        framed = picture.crop((-1, -1, w + 1, h + 1))
        self._chip.write(self._texture, self._x, self._y, w + 2, h + 2, framed.tobytes())
        found = self._places[key] = (self._x + 1, self._y + 1, w, h)
        self._x, self._row = self._x + w + 2, max(self._row, h + 2)
        return found


def _light(color: RGB) -> tuple[float, float, float]:
    return color[0] / 255, color[1] / 255, color[2] / 255


class GpuCanvas:
    def __init__(self, size: tuple[int, int], scale: float, *, software: bool = False) -> None:
        self._size, self._scale = size, scale
        self._chip = Direct3D(*size, SOURCE, software=software)
        try:
            self._frame = self._chip.constants((5 + 2 * MAX_BLOBS) * 4, 0)
            self._marks = self._chip.constants(3 * MAX_MARKS * 4, 1)
            self._words = self._chip.constants(4 * MAX_WORDS * 4, 2)
            self._sheet = Sheet(self._chip)
            self._liquid = self._chip.shader("whole", "liquid")
            self._mark = self._chip.shader("mark", "marked")
            self._word = self._chip.shader("word", "written")
            self.name = self._chip.name
        except BaseException:
            self._chip.close()
            raise
        # Without a graphics card Windows offers its software renderer under this name.
        slow = software or "Basic Render" in self.name
        self.fps_limit = 30 if slow else 240

    def paint(self, scene: Scene) -> bytes:
        chip = self._chip
        blobs, marks = scene.blobs[:MAX_BLOBS], scene.marks[:MAX_MARKS]
        words = self._lay_out(scene)
        chip.fill(self._frame, self._pack(self._about(scene), (5 + 2 * MAX_BLOBS) * 4))
        numbers: list[float] = []
        for mark in marks:
            numbers += mark[:4]
            numbers += (*_light(mark.color), mark.alpha)
            numbers += (mark.radius, mark.ring, mark.share, mark.clip)
        if marks:
            chip.fill(self._marks, self._pack(numbers, 3 * MAX_MARKS * 4))
        if words:
            chip.fill(self._words, self._pack(words, 4 * MAX_WORDS * 4))
        chip.begin()
        if blobs:
            chip.draw(self._liquid, 3)
        if marks:
            chip.draw(self._mark, 6, len(marks))
        if words:
            chip.draw(self._word, 6, len(words) // 16)
        return chip.finish()

    @staticmethod
    def _pack(numbers: list[float], room: int) -> Any:
        data = bytearray(room * 4)
        struct.pack_into(f"{len(numbers)}f", data, 0, *numbers)
        return bytes(data)

    def _about(self, scene: Scene) -> list[float]:
        blobs = scene.blobs[:MAX_BLOBS]
        spare = [0.0] * (4 * (MAX_BLOBS - len(blobs)))
        boxes = [value for blob in blobs for value in blob[:4]]
        rest = [value for blob in blobs for value in (blob.radius, max(0.5, blob.pull), 0.0, 0.0)]
        return [
            *(*self._size, self._scale, len(blobs)),
            *(*_light(FILL), 1.0),
            *(*_light(scene.rim), RIM_SHARE),
            *(*_light(scene.glow), scene.glow_share),
            *(SHADE if blobs else 0.0, HALO, scene.wave, 0.0),
            *boxes,
            *spare,
            *rest,
            *spare,
        ]

    def _lay_out(self, scene: Scene) -> list[float]:
        """Sixteen numbers a word. When the sheet runs full it is emptied and filled once more."""
        for _ in range(2):
            numbers: list[float] = []
            for word in scene.words[:MAX_WORDS]:
                found = self._sheet.find(
                    word.text, max(6, round(word.px * self._scale)), word.strong
                )
                if found is None:
                    self._sheet.clear()
                    break
                x, y, w, h = found
                left, top = word.x * self._scale, word.y * self._scale
                grow_w, grow_h = w * (word.zoom - 1) / 2, h * (word.zoom - 1) / 2
                numbers += (left - grow_w, top - grow_h, left + w + grow_w, top + h + grow_h)
                numbers += (x / SHEET, y / SHEET, (x + w) / SHEET, (y + h) / SHEET)
                numbers += (*_light(word.color), word.alpha)
                numbers += (word.clip, 0.0, 0.0, 0.0)
            else:
                return numbers
        return []

    def close(self) -> None:
        self._chip.close()
