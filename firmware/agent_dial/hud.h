// The look: thin rings, tinted panels and a mascot. Shapes only; what they mean is in agent_dial.ino.
#pragma once
#include <LovyanGFX.h>
#include "hud_fonts.h"

namespace hud {

static constexpr int CX = 180, CY = 180, W = 360, H = 360;
static constexpr uint32_t WHITE = 0xF2FAFF, ICE = 0xA9DDF5, DIM = 0x86AABB, FAINT = 0x24404D;
static LGFX_Sprite *cv = nullptr;
static uint16_t *still = nullptr, *frame = nullptr;
static int start = 0, stepX = 1, stepY = W;  // where (0, 0) lies in the frame, and the way to the next pixel

static uint32_t scale(uint32_t c, float k) {
  return ((uint32_t)(((c >> 16) & 255) * k) << 16) | ((uint32_t)(((c >> 8) & 255) * k) << 8) |
         (uint32_t)((c & 255) * k);
}

// ---- Straight into the frame: the library misdraws smooth text on a turned
// canvas, and its arcs are slow. Pixels are RGB565, high byte first.
static uint16_t raw(uint32_t c) {
  return __builtin_bswap16(((c >> 8) & 0xF800) | ((c >> 5) & 0x07E0) | ((c >> 3) & 0x001F));
}
static uint16_t *at(int x, int y) { return frame + start + x * stepX + y * stepY; }
static uint16_t mix(uint16_t under, uint32_t c, uint32_t k) {  // k: 0..256
  uint32_t u = __builtin_bswap16(under);
  uint32_t ur = (u >> 8) & 0xF8, ug = (u >> 3) & 0xFC, ub = (u << 3) & 0xF8;
  uint32_t r = (ur * (256 - k) + ((c >> 16) & 255) * k) >> 8, g = (ug * (256 - k) + ((c >> 8) & 255) * k) >> 8,
           b = (ub * (256 - k) + (c & 255) * k) >> 8;
  return raw(r << 16 | g << 8 | b);
}

struct Face {
  const HudGlyph *glyphs;
  const uint8_t *pixels;
  int cap;  // height of a capital
};
static const Face XS = {hudXSGlyphs, hudXSPixels, hudXSCap}, S = {hudSGlyphs, hudSPixels, hudSCap},
                  M = {hudMGlyphs, hudMPixels, hudMCap}, L = {hudLGlyphs, hudLPixels, hudLCap};

static const HudGlyph &glyph(const Face &f, char c) { return f.glyphs[c >= 0x20 && c < 0x7E ? c - 0x20 : 0]; }
static int width(const String &s, const Face &f, int track = 0) {  // track: extra space between letters
  int w = -track;
  for (char c : s) w += glyph(f, c).advance + track;
  return w;
}
// Text centred on x, with y at the middle of its capitals.
static void write(const String &s, int x, int y, const Face &f, uint32_t c, int track = 0) {
  x -= width(s, f, track) / 2;
  y += f.cap / 2;
  for (char ch : s) {
    const HudGlyph &g = glyph(f, ch);
    const uint8_t *p = f.pixels + g.at;
    for (int row = 0; row < g.h; row++)
      for (int i = 0; i < g.w; i++, p++) {
        int px = x + g.x + i, py = y + g.y + row;
        if (!*p || px < 0 || px >= W || py < 0 || py >= H) continue;
        uint16_t *d = at(px, py);
        *d = mix(*d, c, *p + 1);
      }
    x += g.advance + track;
  }
}
static String fit(String s, int maxW, const Face &f) {
  if (s.length() > 100) s.remove(100);  // far more than fits
  if (width(s, f) <= maxW) return s;
  while (s.length() > 1 && width(s + "..", f) > maxW) s.remove(s.length() - 1);
  s.trim();
  return s + "..";
}

static void blend(int x, int y, uint32_t c, float k) {  // k: 0..1 coverage
  if (k <= 0 || x < 0 || x >= W || y < 0 || y >= H) return;
  uint16_t *d = at(x, y);
  *d = mix(*d, c, k >= 1 ? 256 : (uint32_t)(k * 256));
}

// A smooth arc with round ends, `w` wide. Degrees run clockwise from 3 o'clock.
struct Arc {
  float r, w, from, sweep;
  uint32_t c;
};
static void arc(const Arc &a, float cx = CX, float cy = CY) {
  const float hw = a.w / 2, edge = hw + 1;
  const bool whole = a.sweep >= 360;
  // The round ends stay inside the sweep.
  float cap = min(hw / a.r, (float)(a.sweep * DEG_TO_RAD / 2)), t0 = a.from * DEG_TO_RAD + cap,
        t1 = (a.from + a.sweep) * DEG_TO_RAD - cap, mid = (t0 + t1) / 2, half = (t1 - t0) / 2;
  float ax = a.r * cosf(t0), ay = a.r * sinf(t0), bx = a.r * cosf(t1), by = a.r * sinf(t1);
  float ux = cosf(mid), uy = sinf(mid), limit = cosf(half);
  float x0 = min(ax, bx), x1 = max(ax, bx), y0 = min(ay, by), y1 = max(ay, by);
  if (whole || ux >= limit) x1 = a.r;
  if (whole || -ux >= limit) x0 = -a.r;
  if (whole || uy >= limit) y1 = a.r;
  if (whole || -uy >= limit) y0 = -a.r;
  const float out2 = (a.r + edge) * (a.r + edge), in = max(0.0f, a.r - edge), in2 = in * in;
  for (int py = max(0, (int)(cy + y0 - edge)); py <= min(H - 1, (int)(cy + y1 + edge) + 1); py++) {
    float y = py - cy;
    for (int px = max(0, (int)(cx + x0 - edge)); px <= min(W - 1, (int)(cx + x1 + edge) + 1); px++) {
      float x = px - cx, d2 = x * x + y * y;
      if (d2 >= out2) continue;
      if (d2 < in2) {  // jump across the hollow middle
        if (x < 0) px = max(px, (int)(cx + sqrtf(in2 - y * y)) - 1);
        continue;
      }
      float d = sqrtf(d2), off;
      if (whole || x * ux + y * uy >= d * limit) off = fabsf(d - a.r);
      else off = sqrtf(min((x - ax) * (x - ax) + (y - ay) * (y - ay), (x - bx) * (x - bx) + (y - by) * (y - by)));
      blend(px, py, a.c, hw + 0.5f - off);
    }
  }
}

static void dot(float cx, float cy, float r, uint32_t c) {
  for (int y = cy - r - 1; y <= cy + r + 1; y++)
    for (int x = cx - r - 1; x <= cx + r + 1; x++) blend(x, y, c, r + 0.5f - hypotf(x - cx, y - cy));
}

static void stroke(float x0, float y0, float x1, float y1, float w, uint32_t c) {
  float dx = x1 - x0, dy = y1 - y0, len2 = dx * dx + dy * dy;
  for (int y = min(y0, y1) - w; y <= max(y0, y1) + w + 1; y++)
    for (int x = min(x0, x1) - w; x <= max(x0, x1) + w + 1; x++) {
      float k = constrain(((x - x0) * dx + (y - y0) * dy) / len2, 0.0f, 1.0f);
      blend(x, y, c, w / 2 + 0.5f - hypotf(x - x0 - k * dx, y - y0 - k * dy));
    }
}

// Signs for what the controls do, about 16 px: turn the knob, press it, swipe.
static void turnSign(float x, float y, uint32_t c) {
  arc({7, 2, -40, 280, c}, x, y);
  stroke(x - 4, y - 6, x - 9, y - 6.5f, 2, c);
  stroke(x - 4, y - 6, x - 4.5f, y - 1, 2, c);
}
static void pressSign(float x, float y, uint32_t c) {
  arc({7, 1.6f, 0, 360, c}, x, y);
  dot(x, y, 2.8f, c);
}
static void swipeSign(float x, float y, int way, uint32_t c) {  // way: -1 left, 1 right
  stroke(x + 3 * way, y, x - 2 * way, y - 5, 2, c);
  stroke(x + 3 * way, y, x - 2 * way, y + 5, 2, c);
}

// A rounded panel centred on (cx, cy), filled `fill` strong (0..1), with an optional thin edge.
static void panel(float cx, float cy, float w, float h, float r, uint32_t c, float fill, float line = 0) {
  float hw = w / 2, hh = h / 2;
  r = min(r, min(hw, hh));
  for (int y = cy - hh - 1; y <= cy + hh + 1; y++)
    for (int x = cx - hw - 1; x <= cx + hw + 1; x++) {
      float qx = fabsf(x - cx) - hw + r, qy = fabsf(y - cy) - hh + r;
      float d = (qx > 0 && qy > 0 ? sqrtf(qx * qx + qy * qy) : max(qx, qy)) - r;  // below 0 is inside
      float k = constrain(0.5f - d, 0.0f, 1.0f);
      float e = line > 0 ? k * constrain(d + line + 0.5f, 0.0f, 1.0f) : 0;
      blend(x, y, c, max(k * fill, e));
    }
}

// The parts that rarely change are drawn once and copied under every frame.
static constexpr int ARCS = 40;
static Arc want[ARCS], have[ARCS];
static int wanted = 0, had = -1;
static void ring(float r, float w, float from, float sweep, uint32_t c) {
  if (wanted < ARCS) want[wanted++] = {r, w, from, sweep, c};
}
static void drawStill() {
  if (still && wanted == had && !memcmp(want, have, wanted * sizeof(Arc))) {
    memcpy(frame, still, cv->bufferLength());
    return;
  }
  cv->fillScreen(TFT_BLACK);
  for (int i = 0; i < wanted; i++) arc(want[i]);
  if (still) memcpy(still, frame, cv->bufferLength());
  memcpy(have, want, sizeof(have));
  had = wanted;
}

// Turn the picture by this many quarters clockwise. The panel is square.
static void turn(int quarters) {
  static const int starts[] = {0, W - 1, W * W - 1, (W - 1) * W}, xs[] = {1, W, -1, -W}, ys[] = {W, -1, -W, 1};
  start = starts[quarters], stepX = xs[quarters], stepY = ys[quarters];
  had = -1;  // the kept layer lies the old way
}

static void begin(LGFX_Sprite *canvas) {
  cv = canvas;
  frame = (uint16_t *)cv->getBuffer();
  still = (uint16_t *)ps_malloc(cv->bufferLength());
}

// Status on a pane of tinted glass; `solid` when it must be noticed.
static void tag(const String &s, int y, uint32_t c, bool solid) {
  panel(CX, y, width(s, S, 2) + 36, 32, 16, c, solid ? 1 : 0.16f, 1.2f);
  write(s, CX, y, S, solid ? 0x000000 : c, 2);
}

static void gauge(int percent, uint32_t c) {
  ring(170, 2, 135, 270, FAINT);
  float sweep = constrain(percent, 0, 100) * 2.7f;
  if (sweep > 0) ring(170, 8, 135, max(sweep, 3.0f), c);
}
static void knob(int percent) {
  float a = (135 + constrain(percent, 0, 100) * 2.7f) * DEG_TO_RAD;
  dot(CX + 170 * cosf(a), CY + 170 * sinf(a), 8, WHITE);
}

static void reactor(int cy, float r, float t, uint32_t c, float glow) {
  arc({r, 1.4f, 0, 360, scale(c, 0.7f)}, CX, cy);
  for (int i = 0; i < 10; i++)
    arc({r - 11, 7, fmodf(t * 30, 360) + i * 36, 25, scale(c, 0.3f + 0.7f * glow)}, CX, cy);
  arc({r - 22, 1.4f, 0, 360, scale(c, 0.7f)}, CX, cy);
  dot(CX, cy, r * 0.36f, scale(c, 0.3f + 0.4f * glow));
  dot(CX, cy, r * (0.18f + 0.1f * glow), WHITE);
}

// Three fine arcs gliding round while an agent works.
static void spinner(int cy, float t, uint32_t c) {
  for (int i = 0; i < 3; i++)
    arc({46.0f - i * 12, 3, fmodf(t * (i & 1 ? -150 : 110 + i * 60), 360), 120.0f + i * 40, scale(c, 1 - i * 0.25f)}, CX, cy);
}

// The mascot acts out what the chosen agent is doing. About 76 * k tall, centred on cy.
enum { ROBOT = 1, CAT, BUNNY, GHOST };
static void pet(int style, int cy, float k, char status, bool trusted, float t, uint32_t c) {
  const bool busy = status == 'w', asks = status == 'b', done = status == 'd', asleep = status == 'i';
  float lift = done ? 3 * fabsf(sinf(t * 2.4f)) : (asleep ? 1 : 1.5f) * sinf(t * (asleep ? 1.1f : 1.8f));
  float y = -8 - lift, body = 19 - lift * 0.5f, tilt = busy ? 1.5f * sinf(t * 0.9f) : 0;
  // Drawn around (0, 0) at full size; lines keep their thickness.
  auto blob = [&](float px, float py, float r, uint32_t col) { dot(CX + px * k, cy + py * k, r * k, col); };
  auto box = [&](float px, float py, float w, float h, float r, uint32_t col, float fill, float line = 0) {
    panel(CX + px * k, cy + py * k, w * k, max(2.0f, h * k), r * k, col, fill, line);
  };

  auto line = [&](float ax, float ay, float bx, float by, float w) {
    stroke(CX + ax * k, cy + ay * k, CX + bx * k, cy + by * k, w, c);
  };

  if (style == GHOST) {  // one sheet, its hem rippling
    float wide = 27;
    arc({wide * k, 1.8f, 180, 180, c}, CX + tilt * k, cy + (y + 4) * k);
    for (int side = -1; side <= 1; side += 2) line(tilt + side * wide, y + 4, side * wide, body + 4, 1.8f);
    for (int i = -1; i <= 1; i++)
      arc({9 * k, 1.8f, 0, 180, c}, CX + i * 18 * k, cy + (body + 4 + (asleep ? 0 : 1.2f * sinf(t * 3 + i * 2))) * k);
    box(tilt / 2, (y + body) / 2 + 1, 50, body - y + 14, 20, c, 0.16f);
  } else {
    if (style == CAT) {
      float flick = asleep ? 0 : 3 * sinf(t * (busy ? 4 : 1.6f));  // tail
      line(16, body + 5, 30, body + 2, 2.4f);
      line(30, body + 2, 34 + flick, body - 10, 2.4f);
      for (int side = -1; side <= 1; side += 2) {
        line(tilt + side * 26, y - 9, tilt + side * 23, y - 29, 2);
        line(tilt + side * 23, y - 29, tilt + side * 9, y - 18, 2);
      }
    } else if (style == BUNNY) {
      float ear = asks || done ? 24 : asleep ? 12 : 19;  // up when it wants you, down asleep
      for (int side = -1; side <= 1; side += 2) box(tilt * 1.4f + side * 12, y - 17 - ear / 2, 11, ear, 5.5f, c, 0.16f, 1.6f);
    } else {
      box(tilt, y - 23, 2, 9, 1, c, 1);  // antenna
      blob(tilt * 1.6f, y - 29, 3.6f, asks ? WHITE : c);
    }
    box(0, body, 34, 17, 8, c, 0.16f, 1.6f);
    if (style == ROBOT) blob(0, body, 3.4f, asleep ? scale(WHITE, 0.4f) : WHITE);
    box(tilt, y, style == ROBOT ? 60 : 54, 37, style == ROBOT ? 16 : 18, c, 0.16f, 1.6f);
    if (style != ROBOT) blob(tilt, y + 8, 2.2f, c);  // nose
    if (style == CAT)
      for (int side = -1; side <= 1; side += 2)
        for (int i = 0; i < 2; i++) line(tilt + side * 21, y + 7 + i * 4, tilt + side * 33, y + 5 + i * 7, 1.2f);
  }

  bool blink = fmodf(t, 4.3f) < 0.13f;
  for (int side = -1; side <= 1; side += 2) {
    float ex = tilt + side * 13, ey = y - 1;
    if (trusted) {  // working on its own: shades on
      box(ex, ey, 20, 12, 4, WHITE, 1);
      box(ex + 4, ey - 2, 6, 2, 1, scale(c, 0.6f), 1);
    } else if (asleep) box(ex, ey + 2, 11, 2.4f, 1.2f, WHITE, 0.7f);
    else if (done) arc({6 * k, 2.6f, 195, 150, WHITE}, CX + ex * k, cy + (ey + 3) * k);
    else if (blink) box(ex, ey, 11, 2.4f, 1.2f, WHITE, 1);
    else if (busy) box(ex + 4 * sinf(t * 1.5f), ey + 3, 7, 10, 3.5f, WHITE, 1);  // reading along
    else blob(ex, ey, asks ? 6 : 5, WHITE);
  }
  if (trusted) box(tilt, y - 3, 10, 2.4f, 1.2f, WHITE, 1);

  if (busy) {  // typing
    for (int side = -1; side <= 1; side += 2) blob(side * 25, 25 - 2.5f * max(0.0f, side * sinf(t * 9)), 3.6f, c);
    box(0, 32, 72, 3, 1.5f, c, 0.8f);
  } else if (asks) {  // waving
    float a = -0.62f + 0.22f * sinf(t * 5);
    for (int i = 0; i < 6; i++) blob(20 + i * 6 * cosf(a), body + i * 6 * sinf(a), i == 5 ? 4.6f : 2, c);
    blob(-23, body + 3, 3.6f, c);
  } else {
    float hand = done ? -6 : 3;  // arms up when finished
    for (int side = -1; side <= 1; side += 2) blob(side * 24, body + hand, 3.6f, c);
  }
  if (asleep)
    for (int i = 0; i < 2; i++) {
      float drift = fmodf(t * 0.35f + i * 0.5f, 1);
      write("z", CX + (42 + drift * 8) * k, cy + (y - 8 - drift * 20) * k, i ? XS : S, scale(c, 1 - drift));
    }
}

}  // namespace hud
